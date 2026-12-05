"""命令行入口。

    python cli.py examples/flange_160.json                 # 生成 + 预览 + 验收
    python cli.py examples/flange_160.json --tamper        # 演示：删掉一个孔
    python cli.py examples/flange_160.json --shift-holes 3 # 演示：整组孔偏移 3mm
    python cli.py examples/plate_200x120.json --tamper-dim 150  # 演示：标注被改错
    python cli.py examples/flange_160.json --dxf some.dxf --audit-only  # 拿 manifest 验收已有图纸
    python cli.py --dxf some.dxf --audit-only              # 只读取外部图纸结构（不做尺寸判定）

关键顺序（codex 评审指出）：**先破坏、再出预览**。
否则屏幕上还是完好图，报告却说缺孔——现场演示会当场露馅。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except AttributeError:
    pass

import ezdxf

from forge import general
from forge.extract import extract, bom, to_markdown
from forge.oqa import audit, summary
from forge.render import build, preview
from forge.schema import Manifest, ManifestError


def tamper(dxf_path: Path) -> str:
    """模拟车间事故：有人删了一个孔，标题栏还写着 6 个。"""
    doc = ezdxf.readfile(str(dxf_path))
    msp = doc.modelspace()
    holes = [e for e in msp if e.dxftype() == "CIRCLE"
             and e.dxf.get("layer", "").upper() == "HOLE"]
    if holes:
        msp.delete_entity(holes[-1])
        doc.saveas(dxf_path)
        return f"已删掉 1 个孔（原有 {len(holes)} 个）"
    return "没有孔可删"


def shift_holes(dxf_path: Path, dx: float, dy: float = 0.0) -> str:
    """模拟另一种事故：孔数没变、直径没变，只有整组孔整体偏了。"""
    doc = ezdxf.readfile(str(dxf_path))
    msp = doc.modelspace()
    n = 0
    for e in list(msp):
        if e.dxftype() == "CIRCLE" and e.dxf.get("layer", "").upper() == "HOLE":
            c = e.dxf.center
            e.dxf.center = (c.x + dx, c.y + dy, c.z)
            n += 1
    if n:
        doc.saveas(dxf_path)
        return f"{n} 个孔整体平移 ({dx:+g}, {dy:+g}) mm"
    return "没有孔可移动"


def tamper_dim(dxf_path: Path, wrong_value: float) -> str:
    """模拟第三种事故：几何没动，有人把尺寸标注改错了。"""
    doc = ezdxf.readfile(str(dxf_path))
    msp = doc.modelspace()
    for e in list(msp):
        if e.dxftype() != "TEXT":
            continue
        if e.dxf.get("layer", "").strip().upper() != "DIM":
            continue
        c = e.dxf.text.strip()
        if re.fullmatch(r"\d+(?:\.\d+)?", c):
            e.dxf.text = f"{wrong_value:g}"
            doc.saveas(dxf_path)
            return f"标注 {c} 被改成 {wrong_value:g}（几何未动）"
    return "没有可改的数字标注"


def _load_manifest(path: str) -> Manifest | None:
    try:
        return Manifest.load(path)
    except (ManifestError, json.JSONDecodeError, FileNotFoundError) as e:
        print(f"[参数错误] {e}", file=sys.stderr)
        return None


def _external_read(dxf: Path, outdir: Path) -> int:
    """外部图纸：只做结构读取与 BOM 提取，不冒充尺寸验收。"""
    print(f"[1/3] 受检图纸  {dxf}")
    facts = extract(dxf)
    print(f"[2/3] 回读  {len(facts.circles)} 圆 / {len(facts.polylines)} 多段线 / "
          f"{len(facts.texts)} 文字")
    checks = general.inspect(dxf)
    s = general.summary(checks)
    print(f"[3/3] 结构读取  {s['通过']}/{s['检查项']} 通过，提示 {s['提示']} 项")
    if facts.read_warnings:
        print("读取说明")
        for w in facts.read_warnings:
            print(f"  - {w}")
    for c in checks:
        if not c.ok:
            print(f"  [提示] {c.name}：{c.actual}")
    bom_rows = bom(facts, dxf)
    print("\n本图未按 manifest 做尺寸判定：只验收模式需要同时给 manifest 才逐项比对。")
    print(to_markdown(bom_rows))
    rp = outdir / f"{dxf.stem}.read-report.json"
    rp.write_text(json.dumps({
        "file": str(dxf),
        "structure": s,
        "warnings": facts.read_warnings,
        "bom": bom_rows,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n读取报告  {rp}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="DrawingForge：manifest → DXF → 回读验收")
    ap.add_argument("manifest", nargs="?", help="manifest JSON 路径（--audit-only 读外部图纸时可省略）")
    ap.add_argument("--out", default="out", help="输出目录")
    ap.add_argument("--dxf", help="只验收模式下要检查的 DXF 路径")
    ap.add_argument("--audit-only", action="store_true", help="不生成，只验收/读取 --dxf 指定的图纸")
    ap.add_argument("--tamper", action="store_true", help="生成后删一个孔，演示验收能否发现")
    ap.add_argument("--shift-holes", type=float, default=0.0,
                    help="生成后把整组孔平移 N mm（默认 0）")
    ap.add_argument("--tamper-dim", type=float, default=0.0,
                    help="生成后把第一个数字标注改成 N（几何不动，演示标注↔几何检查）")
    ap.add_argument("--no-png", action="store_true", help="跳过 PNG 预览")
    args = ap.parse_args(argv)

    outdir = Path(args.out)
    outdir.mkdir(parents=True, exist_ok=True)

    if args.audit_only:
        if not args.dxf:
            print("[用法错误] --audit-only 需要同时给 --dxf", file=sys.stderr)
            return 2
        dxf = Path(args.dxf)
        if not dxf.exists():
            print(f"[文件不存在] {dxf}", file=sys.stderr)
            return 2
        if args.manifest is None:
            return _external_read(dxf, outdir)
        m = _load_manifest(args.manifest)
        if m is None:
            return 2
        stem = dxf.stem
        print(f"[1/3] 受检图纸  {dxf}")
    else:
        if args.manifest is None:
            print("[用法错误] 生成模式需要 manifest JSON 路径", file=sys.stderr)
            return 2
        m = _load_manifest(args.manifest)
        if m is None:
            return 2
        stem = Path(args.manifest).stem
        dxf = build(m, outdir / f"{stem}.dxf")
        print(f"[1/4] 出图  {dxf}")

        # 先破坏，再预览 —— 顺序反了就没法向人证明
        if args.tamper:
            print(f"[!] 破坏注入：{tamper(dxf)}")
        if args.shift_holes:
            print(f"[!] 破坏注入：{shift_holes(dxf, args.shift_holes)}")
        if args.tamper_dim:
            print(f"[!] 破坏注入：{tamper_dim(dxf, args.tamper_dim)}")

        if not args.no_png:
            png = preview(dxf, outdir / f"{stem}.png")
            print(f"[2/4] 预览  {png}")

    facts = extract(dxf)
    print(f"[3/4] 回读  {len(facts.circles)} 圆 / {len(facts.polylines)} 多段线 / "
          f"{len(facts.texts)} 文字")

    checks = audit(m, facts)
    s = summary(checks, facts)
    print(f"[4/4] 验收  {s['通过']}/{s['检查项']} 通过，硬性错误 {s['硬性错误']} 项 "
          f"→ {s['结论']}")
    print(f"    容差依据：{s['tolerance_source']}")

    bad = [c for c in checks if not c.ok]
    if bad:
        print("\n问题清单")
        for c in bad:
            tag = "硬性" if c.severity == "hard" else "提示"
            print(f"  [{tag}] {c.name}：要求 {c.expected}，实测 {c.actual}")

    bom_rows = bom(facts, dxf)
    report = {
        "manifest": m.dump(),
        "summary": s,
        "checks": [c.as_dict() for c in checks],
        "bom": bom_rows,
    }
    rp = outdir / f"{stem}.report.json"
    rp.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n报告  {rp}")
    print(to_markdown(bom_rows))
    return 0 if s["硬性错误"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
