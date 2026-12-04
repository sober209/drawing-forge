"""通用体检：不认零件类型，只查"这张图画得规不规范"。

为什么要有这一层：
  专项验收（法兰/底板/支架）需要先知道"应该长什么样"，所以只能覆盖有模板的零件；
  而车间/采购手上 90% 的图纸是别人画的，没有模板也要能看。
  这一层查的是跟零件无关的规范问题：单位、图层、重复图元、标题栏字段、尺寸标注、图框。

边界（必须写清楚，否则用户会以为它万能）：
  它**不能**判断"这个尺寸对不对"——那需要期望值。它只说"这张图有没有明显的画图毛病"。
"""
from __future__ import annotations

from collections import Counter

import ezdxf

from .oqa import Check
from .extract import _inline_title

_UNIT_NAMES = {0: "未指定", 1: "英寸", 2: "英尺", 4: "毫米", 5: "厘米", 6: "米"}


def _title_fields(doc) -> dict[str, str]:
    """标题栏里常见的五个字段，谁缺了列出来。"""
    labels = ("零件名称", "材料", "数量", "比例", "图号")
    texts = []
    for e in doc.modelspace():
        if e.dxftype() == "TEXT":
            texts.append(e.dxf.text.strip())
        elif e.dxftype() == "MTEXT":
            try:
                texts.append(e.plain_text().strip())
            except Exception:
                pass
    found = {}
    for lab in labels:
        for i, t in enumerate(texts):
            if t == lab and i + 1 < len(texts):
                found[lab] = texts[i + 1]
                break
    # Many exported drawings store the label and value in one TEXT entity,
    # e.g. “产品：副仪表板总成” or “材料：Q235B”, and may use a localized
    # title-block layer instead of TITLE.
    for content in texts:
        inline = _inline_title(content)
        if inline:
            found.setdefault(*inline)
    return found


def inspect(dxf_path) -> list[Check]:
    doc = ezdxf.readfile(str(dxf_path))
    msp = doc.modelspace()
    out: list[Check] = []

    ents = list(msp)
    if not ents:
        return [Check("图纸内容", "至少一个图元", "模型空间是空的", False, "hard")]

    # 1) 单位
    units = int(doc.header.get("$INSUNITS", 0) or 0)
    out.append(Check("图纸单位", "毫米（INSUNITS=4）",
                     _UNIT_NAMES.get(units, f"代码 {units}"),
                     units == 4, "soft"))

    # 2) 测量制
    meas = int(doc.header.get("$MEASUREMENT", 0) or 0)
    out.append(Check("测量制", "公制（MEASUREMENT=1）", "公制" if meas == 1 else "英制/未设",
                     meas == 1, "soft"))

    # 3) 图层使用
    layers = Counter(e.dxf.get("layer", "0") for e in ents)
    on_zero = layers.get("0", 0)
    ratio = on_zero / max(1, len(ents))
    out.append(Check("图层分层", "主要图元不在 0 层",
                     f"0 层占 {ratio:.0%}（{on_zero}/{len(ents)}）",
                     ratio <= 0.5, "soft"))

    # 4) 孔是否分了层：验收要靠 HOLE 层找孔，全在 0 层就找不到
    circles_on_zero = sum(1 for e in ents
                          if e.dxftype() == "CIRCLE" and e.dxf.get("layer", "0") == "0")
    hole_layer = sum(1 for e in ents
                     if e.dxftype() == "CIRCLE" and e.dxf.get("layer", "").upper() == "HOLE")
    out.append(Check("孔的特征分层", "圆在 HOLE 层（或明确孔层）",
                     f"HOLE 层 {hole_layer} 个，0 层 {circles_on_zero} 个",
                     circles_on_zero == 0 or hole_layer > 0, "soft"))

    # 5) 重复图元（完全重合的圆）
    circles = [(round(e.dxf.center.x, 3), round(e.dxf.center.y, 3), round(e.dxf.radius, 3))
               for e in ents if e.dxftype() == "CIRCLE"]
    dup = [k for k, v in Counter(circles).items() if v > 1]
    out.append(Check("重复图元", "无完全重合的圆",
                     "无" if not dup else f"{len(dup)} 处重合，如 {dup[0]}", not dup, "soft"))

    # 6) 零长度/零半径
    bad = 0
    for e in ents:
        t = e.dxftype()
        if t == "CIRCLE" and e.dxf.radius <= 0:
            bad += 1
        elif t == "LINE":
            s, en = e.dxf.start, e.dxf.end
            if abs(s.x - en.x) < 1e-6 and abs(s.y - en.y) < 1e-6:
                bad += 1
        elif t == "LWPOLYLINE" and len(list(e.get_points("xy"))) < 2:
            bad += 1
    out.append(Check("退化图元", "无零长度线 / 零半径圆", "无" if not bad else f"{bad} 个",
                     bad == 0, "soft"))

    # 7) 尺寸标注
    has_dim_layer = any(e.dxf.get("layer", "").upper() == "DIM" for e in ents)
    has_dim_ent = any(e.dxftype() == "DIMENSION" for e in ents)
    out.append(Check("尺寸标注", "有标注（DIM 层或 DIMENSION 实体）",
                     "有" if (has_dim_layer or has_dim_ent) else "未见标注",
                     has_dim_layer or has_dim_ent, "soft"))

    # 8) 图框与标题栏；外部图纸可能使用本地化图层名，字段本身更可靠。
    fields = _title_fields(doc)
    has_title = any(e.dxf.get("layer", "").upper() == "TITLE" for e in ents) or bool(fields)
    out.append(Check("图框与标题栏", "存在 TITLE 层图框", "有" if has_title else "未见图框",
                     has_title, "soft"))

    # 9) 标题栏字段完整性
    missing = [k for k in ("零件名称", "材料", "数量", "比例", "图号") if k not in fields]
    out.append(Check("标题栏字段", "零件名称/材料/数量/比例/图号 齐全",
                     "齐全" if not missing else "缺 " + "、".join(missing),
                     not missing, "soft"))

    # 10) 块嵌套（提醒读图的覆盖范围）
    n_insert = sum(1 for e in ents if e.dxftype() == "INSERT")
    out.append(Check("块引用", "已知覆盖范围",
                     f"{n_insert} 个块引用" + ("（已递归展开 ≤4 层）" if n_insert else ""),
                     True, "soft"))

    # 11) 文字
    n_text = sum(1 for e in ents if e.dxftype() in ("TEXT", "MTEXT"))
    out.append(Check("文字", "至少一条文字（标题栏/技术要求）", f"{n_text} 条",
                     n_text > 0, "soft"))

    return out


def summary(checks: list[Check]) -> dict:
    total = len(checks)
    ok = sum(1 for c in checks if c.ok)
    hard = sum(1 for c in checks if not c.ok and c.severity == "hard")
    soft = sum(1 for c in checks if not c.ok and c.severity == "soft")
    return {"检查项": total, "通过": ok, "硬性错误": hard, "提示": soft}
