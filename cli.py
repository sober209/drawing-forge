"""命令行入口。

    python cli.py examples/flange_160.json            # 生成 + 自检
    python cli.py examples/flange_160.json --tamper   # 故意弄坏一张图，看能不能查出来
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import ezdxf

from forge.extract import extract, bom, to_markdown
from forge.oqa import audit, summary
from forge.render import build, preview
from forge.schema import Manifest, ManifestError


def tamper(dxf_path: Path) -> str:
    """模拟车间常见事故：有人删了一个孔，但标题栏还写着 6 个。"""
    doc = ezdxf.readfile(str(dxf_path))
    msp = doc.modelspace()
    holes = [e for e in msp if e.dxftype() == "CIRCLE"
             and e.dxf.get("layer", "").upper() == "HOLE"]
    if holes:
        msp.delete_entity(holes[-1])
        doc.saveas(dxf_path)
        return f"已删掉 1 个孔（原本 {len(holes)} 个）"
    return "没有孔可删"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="DrawingForge：manifest → DXF → 回读验收")
    ap.add_argument("manifest", help="manifest JSON 路径")
    ap.add_argument("--out", default="out", help="输出目录")
    ap.add_argument("--tamper", action="store_true", help="生成后故意删一个孔，用于演示验收")
    ap.add_argument("--no-png", action="store_true", help="跳过 PNG 预览")
    args = ap.parse_args(argv)

    try:
        m = Manifest.load(args.manifest)
    except (ManifestError, json.JSONDecodeError, FileNotFoundError) as e:
        print(f"[参数错误] {e}", file=sys.stderr)
        return 2

    stem = Path(args.manifest).stem
    outdir = Path(args.out)
    dxf = build(m, outdir / f"{stem}.dxf")
    print(f"[1/4] 出图  {dxf}")

    if not args.no_png:
        png = preview(dxf, outdir / f"{stem}.png")
        print(f"[2/4] 预览  {png}")

    if args.tamper:
        print(f"[!] 破坏注入：{tamper(dxf)}")

    facts = extract(dxf)
    print(f"[3/4] 回读  {len(facts.circles)} 圆 / {len(facts.polylines)} 多段线 / "
          f"{len(facts.texts)} 文字 / {len(facts.layers)} 图层")

    checks = audit(m, facts)
    s = summary(checks)
    print(f"[4/4] 验收  {s['得分']} 分 · {s['结论']}")
    print()
    print(f"{'检查项':<10}{'要求':<18}{'实测':<18}{'结果'}")
    print("-" * 62)
    for c in checks:
        print(f"{c.name:<10}{c.expected:<18}{c.actual:<18}{'OK' if c.ok else 'FAIL'}")
    print()
    print(f"BOM：")
    print(to_markdown(bom(facts, dxf)))

    report = {"manifest": m.dump(), "summary": s,
              "checks": [c.as_dict() for c in checks],
              "bom": bom(facts, dxf)}
    (outdir / f"{stem}.report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n报告：{outdir / f'{stem}.report.json'}")
    return 0 if s["硬性错误"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
