"""把 DXF 读回来，变成可核对的事实。

这一段是从老板桌上的 dxf_demo.py（walk / extract）抽出来并加严的：
  · 递归遍历模型空间与嵌套块
  · 记录图层、图元、文字、包围盒
  · 从标题栏解析零件名称 / 材料 / 数量 → BOM

它**不依赖 render.py**：只读文件，不看内存里的 manifest。
这是"验证独立性"的关键——写图和读图是两套代码。
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from pathlib import Path

import ezdxf


@dataclass
class Facts:
    circles: list[dict] = field(default_factory=list)      # {x,y,r,layer}
    polylines: list[dict] = field(default_factory=list)   # {points,layer}
    lines: list[dict] = field(default_factory=list)        # {p1,p2,layer}
    texts: list[dict] = field(default_factory=list)        # {content,layer,x,y}
    blocks: list[str] = field(default_factory=list)
    layers: list[str] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)
    bbox: tuple[float, float, float, float] | None = None  # minx,miny,maxx,maxy

    # ---------- 派生结论 ----------
    def hole_circles(self) -> list[dict]:
        return [c for c in self.circles if c["layer"].upper() == "HOLE"]

    def outline_circles(self) -> list[dict]:
        return [c for c in self.circles if c["layer"].upper() == "OUTLINE"]

    def width(self) -> float:
        return 0.0 if not self.bbox else self.bbox[2] - self.bbox[0]

    def height(self) -> float:
        return 0.0 if not self.bbox else self.bbox[3] - self.bbox[1]

    def text(self, keyword: str) -> str:
        for t in self.texts:
            if keyword in t["content"]:
                return t["content"]
        return ""


# 标题栏里的"键 值"对：值在同一行的右侧文字里
_TITLE_KEYS = ("零件名称", "材料", "数量", "比例")


def _parse_title_block(texts: list[dict]) -> dict[str, str]:
    out: dict[str, str] = {}
    for t in texts:
        c = t["content"].strip()
        for k in _TITLE_KEYS:
            if c == k:
                # 同一行、更靠右的那条文字就是值
                right = [u for u in texts
                         if abs(u["y"] - t["y"]) < 1.0 and u["x"] > t["x"]]
                if right:
                    out[k] = min(right, key=lambda u: u["x"])["content"].strip()
    return out


def extract(dxf_path: str | Path, max_depth: int = 4) -> Facts:
    doc = ezdxf.readfile(str(dxf_path))
    f = Facts(layers=[l.dxf.name for l in doc.layers])

    def walk(container, source: str, depth: int = 0):
        for e in container:
            t = e.dxftype()
            f.counts[t] = f.counts.get(t, 0) + 1
            layer = e.dxf.get("layer", "0")

            if t == "CIRCLE":
                f.circles.append({"x": e.dxf.center.x, "y": e.dxf.center.y,
                                  "r": e.dxf.radius, "layer": layer})
            elif t == "LINE":
                f.lines.append({"p1": tuple(e.dxf.start)[:2],
                                "p2": tuple(e.dxf.end)[:2], "layer": layer})
            elif t == "LWPOLYLINE":
                f.polylines.append({"points": [(p[0], p[1]) for p in e.get_points("xy")],
                                    "layer": layer})
            elif t in ("TEXT", "MTEXT"):
                try:
                    content = e.plain_text() if t == "MTEXT" else e.dxf.text
                except Exception:
                    content = ""
                ins = e.dxf.insert
                f.texts.append({"content": content, "layer": layer,
                                "x": ins.x, "y": ins.y})
            elif t == "INSERT":
                f.blocks.append(e.dxf.name)
                if depth < max_depth:
                    try:
                        walk(e.virtual_entities(), f"{source}>{e.dxf.name}", depth + 1)
                    except Exception:
                        pass

    walk(doc.modelspace(), "模型空间")

    xs, ys = [], []
    for c in f.circles:
        xs += [c["x"] - c["r"], c["x"] + c["r"]]
        ys += [c["y"] - c["r"], c["y"] + c["r"]]
    for pl in f.polylines:
        xs += [p[0] for p in pl["points"]]
        ys += [p[1] for p in pl["points"]]
    for ln in f.lines:
        xs += [ln["p1"][0], ln["p2"][0]]
        ys += [ln["p1"][1], ln["p2"][1]]
    if xs and ys:
        f.bbox = (min(xs), min(ys), max(xs), max(ys))

    return f


def bom(f: Facts, dxf_path: str | Path) -> list[dict]:
    """一行一个零件。真实项目里这里会按块展开成多行。"""
    title = _parse_title_block(f.texts)
    name = title.get("零件名称") or Path(dxf_path).stem
    qty_txt = title.get("数量", "1")
    try:
        qty = int(re.sub(r"\D", "", qty_txt) or 1)
    except ValueError:
        qty = 1
    holes = f.hole_circles()
    d = sorted({round(c["r"] * 2, 2) for c in holes})
    return [{
        "零件名称": name,
        "材料": title.get("材料", ""),
        "数量": qty,
        "孔数": len(holes),
        "孔径": " / ".join(f"Ø{x:g}" for x in d),
        "备注": "自动提取",
    }]


def to_markdown(rows: list[dict]) -> str:
    if not rows:
        return "（无数据）"
    cols = list(rows[0].keys())
    out = ["| " + " | ".join(cols) + " |", "|" + "|".join(["---"] * len(cols)) + "|"]
    for r in rows:
        out.append("| " + " | ".join(str(r[c]) for c in cols) + " |")
    return "\n".join(out)
