"""把 DXF 读回来，变成可核对的事实。

这一段是从老板桌上的 dxf_demo.py（walk / extract）抽出来并加严的：
  · 递归遍历模型空间与嵌套块
  · 记录图层、图元、文字、包围盒
  · 从标题栏解析零件名称 / 材料 / 数量 → BOM（支持“标签：值”单条文字和“标签、值”并列文字）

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
    insunits: int | None = None
    unit_name: str = "未知"
    notes: list[str] = field(default_factory=list)
    bom_rows: list[dict] = field(default_factory=list)
    title: dict[str, str] = field(default_factory=dict)
    tol_grade: str | None = None
    tol_grade_source: str = "程序默认"
    unit_conflict: str = ""
    dims: list[dict] = field(default_factory=list)
    label_values: list[float] = field(default_factory=list)  # 尺寸标注/直径/PCD 文本里的数值，用于标注↔几何一致性
    root_counts: dict[str, int] = field(default_factory=dict)
    read_warnings: list[str] = field(default_factory=list)
    paper_layouts: dict[str, int] = field(default_factory=dict)
    geometry_method: str = ""
    inferred_outline: list[dict] = field(default_factory=list)
    inferred_outer: list[dict] = field(default_factory=list)
    inferred_holes: list[dict] = field(default_factory=list)

    # Geometry is normalized to mm only when INSUNITS is explicitly recognized.
    @property
    def unit_scale(self) -> float | None:
        return {1: 25.4, 2: 304.8, 3: 1609344.0, 4: 1.0, 5: 10.0,
                6: 1000.0, 7: 1000000.0, 8: 0.0000254, 9: 0.0254,
                10: 914.4, 11: 0.0000001, 12: 0.000001, 13: 0.001,
                14: 100.0, 15: 10000.0, 16: 100000.0}.get(self.insunits)

    def hole_circles(self) -> list[dict]:
        if self.geometry_method == "图层语义":
            return [c for c in self.circles if c["layer"].upper() == "HOLE"]
        return self.inferred_holes

    def outline_circles(self) -> list[dict]:
        if self.geometry_method == "图层语义":
            return [c for c in self.circles if c["layer"].upper() == "OUTLINE"]
        return self.inferred_outer

    def outline_polylines(self) -> list[dict]:
        if self.geometry_method == "图层语义":
            return [p for p in self.polylines if p["layer"].upper() == "OUTLINE"]
        return self.inferred_outline

    @property
    def read_level(self) -> int:
        if self.geometry_method and self.unit_scale is not None and not self.unit_conflict and not self.read_warnings:
            return 2
        return 1 if self.title or self.bom_rows else 0

    def assessment_reason(self) -> str:
        reasons = []
        if self.unit_scale is None:
            reasons.append("单位未知，请确认（未默认按毫米解释）")
        if self.unit_conflict:
            reasons.append("单位声明冲突：" + self.unit_conflict)
        if self.read_warnings:
            reasons.extend(self.read_warnings)
        if not self.geometry_method:
            reasons.append("未识别到单一零件的可验收轮廓与孔集合；多零件/装配图需要逐件选择，不能按整图套用零件模板")
        return "；".join(reasons) or "几何可读取，待人工提供验收依据"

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
_TITLE_KEYS = ("零件名称", "产品", "名称", "材料", "数量", "比例", "图号", "编号",
               "版本", "日期", "单位", "设计", "制图", "张数", "页码")
_TITLE_ALIASES = {"产品": "零件名称", "名称": "零件名称", "编号": "图号", "制图": "设计", "页码": "张数"}


def _inline_title(content: str) -> tuple[str, str] | None:
    """解析工程图里常见的「标签：值」单条文字格式。"""
    text = re.sub(r"\s+", " ", content).strip()
    match = re.match(r"^(零件名称|产品|名称|材料|数量|比例|图号|编号|版本|日期|单位|设计|制图|张数|页码)\s*[:：]\s*(.+?)\s*$", text)
    if not match:
        return None
    return _TITLE_ALIASES.get(match.group(1), match.group(1)), match.group(2).strip()


def parse_tolerance_grade(notes: list[str]) -> tuple[str | None, str]:
    """从技术要求读取 GB/T 1804 未注公差等级；缺等级按 m，但留下依据说明。"""
    text = " ".join(notes)
    if not re.search(r"GB\s*/?\s*T?\s*1804|GB1804", text, re.I):
        return None, "程序默认"
    match = re.search(r"(?:GB\s*/?\s*T?\s*1804|GB1804)\s*[-－]?\s*([mfcv])\b", text, re.I)
    if match:
        grade = match.group(1).lower()
        return grade, f"GB/T 1804-{grade}"
    return "m", "GB/T 1804-m（未指定等级，按 m 级）"


def _collect_label_values(f: "Facts") -> list[float]:
    """图纸上的尺寸标注值，按来源汇总：

    - DIMENSION 实体（外部图纸）：e.get_measurement()
    - DIM/标注 图层上的纯数字文字（我们自己手写的线性尺寸）
    - 任意文字里的「Ø12」「PCD 120」模式（直径标签与分布圆标注）

    只取数值、不判断对错；对错在 oqa 的「标注↔几何」检查里判。
    """
    vals: set[float] = set()
    for d in f.dims:
        v = d.get("value")
        if v is not None:
            vals.add(round(float(v), 3))
    for t in f.texts:
        c = t["content"].strip()
        if t["layer"].strip().upper() in ("DIM", "标注"):
            m = re.fullmatch(r"\d+(?:\.\d+)?", c)
            if m:
                vals.add(round(float(m.group()), 3))
        for m in re.finditer(r"Ø\s*(\d+(?:\.\d+)?)", c):
            vals.add(round(float(m.group(1)), 3))
        for m in re.finditer(r"PCD\s*(\d+(?:\.\d+)?)", c, re.I):
            vals.add(round(float(m.group(1)), 3))
    return sorted(vals)


def _parse_title_block(texts: list[dict]) -> dict[str, str]:
    out: dict[str, str] = {}
    for t in texts:
        c = t["content"].strip()
        inline = _inline_title(c)
        if inline:
            out.setdefault(*inline)
            continue
        for k in _TITLE_KEYS:
            if c == k:
                # 同一行、更靠右的那条文字就是值
                right = [u for u in texts
                         if abs(u["y"] - t["y"]) < 1.0 and u["x"] > t["x"]
                         and u["content"].strip() not in _TITLE_KEYS
                         and not _inline_title(u["content"])
                         and u.get("source") == t.get("source")]
                if right:
                    out.setdefault(_TITLE_ALIASES.get(k, k), min(right, key=lambda u: u["x"])["content"].strip())
    return out


def _area(points):
    return abs(sum(x * points[(i+1) % len(points)][1] - points[(i+1) % len(points)][0] * y
                   for i, (x, y) in enumerate(points))) / 2


def _inside(points, x, y):
    inside = False
    for i, (ax, ay) in enumerate(points):
        bx, by = points[(i+1) % len(points)]
        if (ay > y) != (by > y) and x < (bx-ax) * (y-ay) / (by-ay) + ax:
            inside = not inside
    return inside


def _classify_geometry(f):
    if f.unit_scale is None:
        return
    if any(c["layer"].upper() == "OUTLINE" for c in f.circles) or any(p["layer"].upper() == "OUTLINE" for p in f.polylines):
        # Even zero holes is a measurable fact; keep deleted-hole tests effective.
        f.geometry_method = "图层语义"
        return
    if f.bom_rows:
        return  # Assembly contexts require selecting an individual part.
    excluded = {"图框", "标注", "文字说明", "title", "dim", "center", "defpoints"}
    polygons = [p for p in f.polylines if p.get("closed") and p["layer"].casefold() not in excluded and _area(p["points"]) > 0]
    polygons.sort(key=lambda p: _area(p["points"]), reverse=True)
    if polygons:
        outer = polygons[0]
        # Smaller disconnected polygons indicate several parts rather than one outline.
        if any(not all(_inside(outer["points"], x, y) for x,y in p["points"]) for p in polygons[1:]):
            return
        f.inferred_outline = [outer]
        f.inferred_holes = [c for c in f.circles if c["layer"].casefold() not in excluded
                            and 2 <= c["r"] * 2 <= 200 and c["r"] >= 2
                            and _inside(outer["points"], c["x"], c["y"])]
        f.geometry_method = "闭合轮廓几何推断（需人工复核）"
        return
    circles = sorted([c for c in f.circles if c["layer"].casefold() not in excluded and c["r"] >= 2], key=lambda c:c["r"], reverse=True)
    if len(circles) >= 2:
        outer = circles[0]
        concentric = [c for c in circles[1:] if math.hypot(c["x"]-outer["x"], c["y"]-outer["y"]) < 1e-6]
        if len(concentric) == 1 and all(math.hypot(c["x"]-outer["x"],c["y"]-outer["y"]) + c["r"] <= outer["r"] for c in circles[1:]):
            f.inferred_outer = [outer, concentric[0]]
            f.inferred_holes = [c for c in circles[1:] if c is not concentric[0] and 2 <= 2*c["r"] <= 200]
            f.geometry_method = "同心轮廓几何推断（需人工复核）"


def extract(dxf_path: str | Path, max_depth: int = 4) -> Facts:
    """独立读取模型空间，转换几何为 mm；纸空间仅统计，不参与尺寸结论。"""
    from ezdxf.math import Matrix44
    doc = ezdxf.readfile(str(dxf_path))
    units = int(doc.header.get("$INSUNITS", 0) or 0)
    unit_name = {0: "未知", 1: "英寸", 2: "英尺", 4: "毫米", 5: "厘米", 6: "米"}.get(units, f"代码 {units}")
    f = Facts(layers=[l.dxf.name for l in doc.layers], insunits=units, unit_name=unit_name)
    f.paper_layouts = {layout.name: len(layout) for layout in doc.layouts if layout.name != "Model" and len(layout)}
    if f.paper_layouts:
        f.read_warnings.append("存在图纸空间内容，仅统计，尚未展开读取")
    for e in doc.modelspace():
        f.root_counts[e.dxftype()] = f.root_counts.get(e.dxftype(), 0) + 1
    scale = f.unit_scale if f.unit_scale is not None else 1.0

    def add_text(entity, source, matrix, layer):
        try:
            content = entity.plain_text() if entity.dxftype() == "MTEXT" else entity.dxf.text
            pos = matrix.transform(entity.dxf.insert)
            f.texts.append({"content": content, "layer": layer, "source": source,
                            "x": pos.x * scale, "y": pos.y * scale})
            return content
        except Exception:
            f.read_warnings.append("有文字无法展开读取")
            return ""

    def walk(container, source="模型空间", depth=0, matrix=None, inherited="0"):
        matrix = matrix if matrix is not None else Matrix44()
        for original in container:
            t = original.dxftype()
            f.counts[t] = f.counts.get(t, 0) + 1
            layer = original.dxf.get("layer", "0")
            if layer == "0":
                layer = inherited
            if t == "INSERT":
                f.blocks.append(original.dxf.name)
                # Ported from dxf_demo.py: collect reference attributes; pure geometry blocks are not BOM rows.
                attrs = {att.dxf.tag: (att.dxf.text or "").strip() for att in original.attribs}
                if attrs:
                    pos = matrix.transform(original.dxf.insert)
                    f.bom_rows.append({"块名": original.dxf.name, "来源": source,
                                       "位置": str((pos.x*scale,pos.y*scale)), **attrs})
                for att in original.attribs:
                    f.counts["ATTRIB"] = f.counts.get("ATTRIB", 0) + 1
                    add_text(att, source+">"+original.dxf.name, matrix, layer)
                if depth >= max_depth:
                    f.read_warnings.append(f"块递归超过 {max_depth} 层：{original.dxf.name}")
                    continue
                try:
                    block = doc.blocks.get(original.dxf.name)
                    if block.block.dxf.flags & 12:
                        f.read_warnings.append("外部参照未展开：" + original.dxf.name)
                        continue
                    if original.mcount > 1:
                        for insert in original.multi_insert():
                            walk([insert], source, depth, matrix, layer)
                    else:
                        walk(block, source+">"+original.dxf.name, depth+1, original.matrix44() @ matrix, layer)
                except Exception:
                    f.read_warnings.append("块无法完整展开：" + original.dxf.name)
                continue
            if t in ("TEXT", "MTEXT"):
                add_text(original, source, matrix, layer)
                continue
            if t == "ATTDEF":
                continue  # Defaults are not instance attributes.
            try:
                e = original.copy()
                e.transform(matrix)
                if t == "CIRCLE":
                    f.circles.append({"x":e.dxf.center.x*scale, "y":e.dxf.center.y*scale, "r":e.dxf.radius*scale, "layer":layer, "source":source})
                elif t == "LINE":
                    f.lines.append({"p1":tuple(v*scale for v in tuple(e.dxf.start)[:2]), "p2":tuple(v*scale for v in tuple(e.dxf.end)[:2]), "layer":layer})
                elif t in ("LWPOLYLINE", "POLYLINE"):
                    pts = [(p[0]*scale,p[1]*scale) for p in e.get_points("xy")] if t == "LWPOLYLINE" else [(v.dxf.location.x*scale,v.dxf.location.y*scale) for v in e.vertices]
                    curved = (any(abs(p[4]) > 1e-10 for p in e.get_points()) if t == "LWPOLYLINE" else any(abs(v.dxf.get("bulge",0))>1e-10 for v in e.vertices))
                    if curved:
                        f.read_warnings.append("带弧段的多段线暂不做尺寸验收")
                    f.polylines.append({"points":pts,"layer":layer,"closed":bool(e.is_closed),"source":source})
                elif t == "DIMENSION":
                    try:
                        value = float(e.get_measurement()) * scale
                    except Exception:
                        value = None
                    pos = e.dxf.get("defpoint2",e.dxf.defpoint)
                    f.dims.append({"text":e.dxf.get("text", ""), "value":value,"pos":tuple(pos)[:2],"type":e.dxf.dimtype & 15,"layer":layer})
                elif t in ("ELLIPSE", "3DSOLID", "SPLINE", "ARC"):
                    f.read_warnings.append(t + " 尚未用于尺寸验收")
            except Exception:
                f.read_warnings.append(t + " 无法变换或读取（可能为非均匀缩放）")

    walk(doc.modelspace())
    f.read_warnings = list(dict.fromkeys(f.read_warnings))
    f.title = _parse_title_block([t for t in f.texts if t.get("source") == "模型空间"])
    f.notes = [t["content"] for t in f.texts if any(k in t["content"] for k in ("技术要求","未注","GB/T","GB1804"))]
    f.tol_grade, f.tol_grade_source = parse_tolerance_grade(f.notes)
    f.label_values = _collect_label_values(f)
    header_unit = {"毫米":"mm","厘米":"cm","米":"m","英寸":"inch"}.get(f.unit_name)
    title_unit = {"毫米":"mm","厘米":"cm","米":"m","英寸":"inch"}.get(f.title.get("单位","").lower(), f.title.get("单位","").lower())
    if header_unit and title_unit and header_unit != title_unit:
        f.unit_conflict = f"文件头单位={f.unit_name}，标题栏单位={f.title.get('单位')}"
    _classify_geometry(f)
    xs, ys = [], []
    for c in f.circles:
        xs += [c["x"]-c["r"],c["x"]+c["r"]]; ys += [c["y"]-c["r"],c["y"]+c["r"]]
    for p in f.polylines:
        xs += [v[0] for v in p["points"]]; ys += [v[1] for v in p["points"]]
    for ln in f.lines:
        xs += [ln["p1"][0],ln["p2"][0]]; ys += [ln["p1"][1],ln["p2"][1]]
    if xs and ys:
        f.bbox = min(xs),min(ys),max(xs),max(ys)
    return f


def bom(f: Facts, dxf_path: str | Path) -> list[dict]:
    """一行一个零件。真实项目里这里会按块展开成多行。"""
    if f.bom_rows:
        unique: dict[str, dict] = {}
        for raw in f.bom_rows:
            code = raw.get("零件编号", "") or f"(无编号) {len(unique) + 1}"
            row = unique.setdefault(code, {"零件编号": code, "零件名称": [], "数量": [], "材料": [], "备注": "自动提取"})
            for field_name in ("零件名称", "数量", "材料"):
                value = raw.get(field_name, "").strip()
                if value and value not in row[field_name]:
                    row[field_name].append(value)
            if len(row["零件名称"]) > 1 or len(row["数量"]) > 1:
                row["备注"] = "同编号多行，需人工确认"
        return [{"零件编号": row["零件编号"], "零件名称": " / ".join(row["零件名称"]),
                 "材料": " / ".join(row["材料"]), "数量": " / ".join(row["数量"]),
                 "孔数": "—", "孔径": "—", "备注": row["备注"]} for row in unique.values()]
    title = _parse_title_block(f.texts)
    name = title.get("零件名称") or Path(dxf_path).stem
    qty_txt = title.get("数量", "")
    try:
        qty = int(qty_txt) if qty_txt.isdigit() else "—"
    except ValueError:
        qty = "—"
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
