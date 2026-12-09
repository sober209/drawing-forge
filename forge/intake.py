"""对话 / 文件 → 待确认参数（需求入口层）

设计原则（codex 评审后定稿）：
  1. 这一层**不建模、不猜**。它只做三件事：从话里抠出候选值 → 标来源 → 报缺什么。
  2. 每个值都带 `source`（谁说的）和 `status`（可用了 / 单位缺失 / 冲突），
     缺失绝不套用表单默认值——那正是"看起来对但其实没依据"的源头。
  3. 支持范围写死：当前只认**四角等径通孔的安装底板**。
     圆柱、齿轮、盲孔、沉孔这类不支持的，直接说"不支持"，不偷偷降级成别的零件。
  4. 只做确定性解析（正则 + 单位换算），不做"任意自然语言理解"的承诺。
     演示时说什么就得是什么，不能靠模型心情。
"""
from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from typing import Any

# ---------------------------------------------------------------- 契约

FIELDS = ["length", "width", "thickness", "hole_d", "margin", "material", "qty"]
LENGTH_FIELDS = frozenset(FIELDS) - {"material", "qty"}

LABEL = {
    "length": "长",
    "width": "宽",
    "thickness": "板厚",
    "hole_d": "四角通孔直径",
    "margin": "孔心距边",
    "material": "材料",
    "qty": "数量",
}

UNIT_HINT = {
    "length": "例：200 或 20 厘米",
    "width": "例：120 或 12 厘米",
    "thickness": "例：6 毫米",
    "hole_d": "例：Ø8",
    "margin": "例：15 毫米",
    "material": "例：Q235B",
    "qty": "例：2",
}

# 只认底板；出现这些词就明确拒绝，避免"硬塞成法兰"
UNSUPPORTED = (
    "圆柱", "轴", "套筒", "齿轮", "蜗轮", "涡轮", "弯头", "三通",
    "盲孔", "沉孔", "沉头", "螺纹孔", "内螺纹", "倒角孔", "锥孔",
    "装配", "总成", "焊接件", "钣金折弯",
)

PLATE_HINT = ("底板", "板", "plate", "安装板", "平板")


class IntakeError(Exception):
    """解析失败（格式/单位/不支持）。"""


class UnsupportedError(IntakeError):
    """零件类型不在当前支持范围。"""


@dataclass
class Cand:
    value: Any = None
    unit: str = ""          # 归一化后的单位，长度类固定 mm
    raw: str = ""           # 原话片段，用于"依据"展示
    source: str = ""        # 对话 / CSV
    status: str = "ok"      # ok | unit_missing | conflict
    extractor: str = ""     # AI 服务与模型；与原文依据分开保存

    def as_dict(self) -> dict:
        return {"value": self.value, "unit": self.unit, "raw": self.raw,
                "source": self.source, "status": self.status, "extractor": self.extractor}


# ---------------------------------------------------------------- 数字与单位

_UNIT = r"(毫米|mm|厘米|cm|米|m(?!m))"
_NUM = r"(\d+(?:\.\d+)?)"
UNKNOWN_LENGTH_UNIT = re.compile(r"\s*(inch(?:es)?|in\b|英寸|英尺|ft\b|feet\b|yd\b|微米|um\b|μm\b|µm\b)", re.I)

_TO_MM = {"毫米": 1.0, "mm": 1.0, "": 1.0,
          "厘米": 10.0, "cm": 10.0,
          "米": 1000.0, "m": 1000.0}


def to_mm(value: float, unit: str) -> float:
    if unit not in _TO_MM:
        raise IntakeError(f"不认识的单位：{unit}")
    return round(value * _TO_MM[unit], 3)


def _grab(text: str, pattern: str) -> tuple[float, str, str] | None:
    """返回 (数值, 单位, 原话片段)。单位可能为空串——那就要追问。"""
    m = re.search(pattern, text, re.IGNORECASE)
    if not m:
        return None
    num = float(m.group(1))
    unit = (m.group(2) or "").lower() if m.lastindex and m.lastindex >= 2 else ""
    unit = {"mm": "mm", "cm": "cm", "m": "m"}.get(unit, unit)
    return num, unit, m.group(0)


def _len_field(text: str, pattern: str, source: str) -> Cand | None:
    match = re.search(pattern, text, re.I)
    unknown = UNKNOWN_LENGTH_UNIT.match(text, match.end()) if match else None
    if unknown:
        return Cand(unit=unknown.group(1), raw=text[match.start():unknown.end()],
                    source=source, status="unit_unknown")
    hit = _grab(text, pattern)
    if not hit:
        return None
    num, unit, raw = hit
    if not unit:
        return Cand(value=None, unit="", raw=raw, source=source, status="unit_missing")
    return Cand(value=to_mm(num, unit), unit="mm", raw=raw, source=source, status="ok")


# ---------------------------------------------------------------- 对话解析

_PAT = {
    "length": r"(?:长度|长)\s*[:：]?\s*" + _NUM + r"\s*" + _UNIT + r"?",
    "width": r"(?:宽度|宽)\s*[:：]?\s*" + _NUM + r"\s*" + _UNIT + r"?",
    "thickness": r"(?:板厚|厚度|厚)\s*[:：]?\s*" + _NUM + r"\s*" + _UNIT + r"?",
    "margin": r"(?:孔心距边|孔中心距边|距边|边距)\s*[:：]?\s*" + _NUM + r"\s*" + _UNIT + r"?",
    "hole_d": r"(?:四角通孔直径|通孔直径|孔直径|孔径|Ø|ø|Φ|φ)\s*[:：]?\s*" + _NUM + r"\s*" + _UNIT + r"?",
}

_MATERIAL = r"(Q\d{3}[A-Z]?|45#?|40Cr|20CrMnTi|304|316L?|6061|7075|ABS|PC|POM|尼龙|铝合金|不锈钢|碳钢)"
_QTY = r"(?:数量|共)\s*[:：]?\s*" + _NUM + r"\s*(?:件|个|pcs)?"


def parse_plate_message(text: str) -> dict[str, Cand]:
    """从一句话里抠出底板参数。不支持的零件直接抛 UnsupportedError。"""
    t = (text or "").strip()
    if not t:
        raise IntakeError("没有内容。")
    for bad in UNSUPPORTED:
        if bad in t:
            raise UnsupportedError(
                f"「{bad}」不在当前支持范围。这一版只做**四角等径通孔的安装底板**；"
                "圆柱、盲孔、沉孔、装配体、钣金折弯都还没有可靠的出图与验收规则，"
                "硬套成底板只会给你一张看起来对、其实不对的图。"
            )

    out: dict[str, Cand] = {}
    for name, pat in _PAT.items():
        c = _len_field(t, pat, "对话")
        if c:
            out[name] = c

    m = re.search(_MATERIAL, t, re.IGNORECASE)
    if m:
        out["material"] = Cand(value=m.group(1).upper() if m.group(1).lower().startswith("q")
                               else m.group(1), raw=m.group(0), source="对话")

    q = _grab(t, _QTY)
    if q:
        out["qty"] = Cand(value=int(round(q[0])), raw=q[2], source="对话")
    return out


# ---------------------------------------------------------------- CSV 解析

CSV_COLS = ["length", "width", "thickness", "hole_d", "margin", "material", "qty", "units"]


def parse_plate_csv(data: bytes) -> dict[str, Cand]:
    """单行参数表。列名固定，不做模糊映射——列名不对就报错，别猜。"""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = data.decode("gb18030")
        except UnicodeDecodeError as e:
            raise IntakeError("CSV 编码不认（试过 utf-8 与 gb18030）。") from e

    rows = [r for r in csv.DictReader(io.StringIO(text)) if any((v or "").strip() for v in r.values())]
    if not rows:
        raise IntakeError("CSV 里没有数据行。")
    if len(rows) > 1:
        raise IntakeError(f"CSV 有 {len(rows)} 行。这一版一次只处理 1 行，避免「到底按哪行算」说不清。")

    row = {k.strip().lower(): (v or "").strip() for k, v in rows[0].items() if k}
    unknown = [k for k in row if k not in CSV_COLS]
    if unknown:
        raise IntakeError(f"CSV 有未知列：{', '.join(unknown)}。只认 {', '.join(CSV_COLS)}。")

    units = (row.get("units") or "mm").lower()
    if units not in ("mm", "cm"):
        raise IntakeError(f"CSV 的 units 只能是 mm 或 cm，收到 {units!r}。")

    out: dict[str, Cand] = {}
    for name in ("length", "width", "thickness", "hole_d", "margin"):
        raw = row.get(name, "")
        if not raw:
            continue
        try:
            val = float(raw)
        except ValueError as e:
            raise IntakeError(f"CSV 的 {name} 不是数字：{raw!r}") from e
        out[name] = Cand(value=to_mm(val, units), unit="mm", raw=f"{raw} {units}",
                         source="CSV", status="ok")

    if row.get("material"):
        out["material"] = Cand(value=row["material"], raw=row["material"], source="CSV")
    if row.get("qty"):
        try:
            out["qty"] = Cand(value=int(float(row["qty"])), raw=row["qty"], source="CSV")
        except ValueError as e:
            raise IntakeError(f"CSV 的 qty 不是整数：{row['qty']!r}") from e
    if not out:
        raise IntakeError("CSV 里没有可用的参数列。")
    return out


# ---------------------------------------------------------------- 合并 / 追问 / 确认

def merge(draft: dict[str, Cand], new: dict[str, Cand]
          ) -> tuple[dict[str, Cand], list[str], list[tuple[str, Cand, Cand]]]:
    """把新候选并进草稿。

    两种"值不一样"必须区分，否则用户每改一次口就要被盘问一次：

      · **同一来源**（都是对话）：后说的就是修改，直接采用，只记一笔 revisions。
        用户说「数量 2」→「数量 4」，那是他改主意了，不是系统发现了矛盾。
      · **不同来源**（对话 vs CSV）：才是真冲突，标 conflict 让人选，绝不自动覆盖。

    另外：新话里某个字段**没写单位**时，不能默默沿用上一次的值——
    那正是"看起来对、其实没依据"的地方，一律退回 unit_missing 卡住生成。

    返回 (草稿, 冲突字段名列表, 修改记录)。
    """
    conflicts: list[str] = []
    revisions: list[tuple[str, Cand, Cand]] = []
    for name, cand in new.items():
        old = draft.get(name)
        if cand.value is None:
            draft[name] = cand
            continue
        if old is None or old.status != "ok" or old.value is None:
            draft[name] = cand
            continue
        if cand.value == old.value:
            continue
        if old.source == cand.source:
            draft[name] = cand
            revisions.append((name, old, cand))
            continue
        merged = Cand(value=None, raw=f"{old.raw}（{old.source}） vs {cand.raw}（{cand.source}）",
                      source="冲突", status="conflict")
        draft[name] = merged
        draft[name]._conflict = {"old": old, "new": cand}  # type: ignore[attr-defined]
        conflicts.append(name)
    return draft, conflicts, revisions


def conflict_options(cand: Cand) -> list[str]:
    c = getattr(cand, "_conflict", None)
    if not c:
        return []
    return [f"{c['old'].raw}（{c['old'].source}）",
            f"{c['new'].raw}（{c['new'].source}）"]


def resolve_conflict(cand: Cand, option_index: int) -> Cand:
    c = getattr(cand, "_conflict", None)
    if not c:
        return cand
    pick = c["old"] if option_index == 0 else c["new"]
    return Cand(value=pick.value, unit=pick.unit, raw=f"{pick.raw}（{pick.source}，人工选定）",
                source=pick.source, status="ok", extractor=pick.extractor)


def apply_unit_statement(draft: dict[str, Cand], text: str) -> list[str]:
    """处理"单位都是毫米"这类补单位的一句话。

    只在**整句没有数字**时才生效——有数字就说明是在改值，不在这里处理。
    返回被补齐的字段名。
    """
    t = (text or "").strip().lower()
    if not t or re.search(r"\d", t):
        return []
    if re.search(r"毫米|mm", t):
        unit = "mm"
    elif re.search(r"厘米|cm", t):
        unit = "cm"
    else:
        return []
    fixed: list[str] = []
    for name, c in list(draft.items()):
        if name not in LENGTH_FIELDS or c.status != "unit_missing":
            continue
        m = re.search(r"(\d+(?:\.\d+)?)", c.raw)
        if not m:
            continue
        draft[name] = Cand(value=to_mm(float(m.group(1)), unit), unit="mm",
                           raw=f"{c.raw}，补单位 {unit}", source=c.source, status="ok", extractor=c.extractor)
        fixed.append(name)
    return fixed


def missing(draft: dict[str, Cand]) -> list[str]:
    return [f for f in FIELDS if f not in draft or draft[f].status != "ok" or draft[f].value is None]


def question(field_name: str) -> str:
    """按固定顺序追问，一次只问一句——像饼CAD 那样问关键缺项。"""
    label = LABEL[field_name]
    hint = UNIT_HINT[field_name]
    if field_name in ("material", "qty"):
        return f"{label}是什么？（{hint}）"
    return f"{label}是多少？没有单位我会再问一次（{hint}）"


def confirm_rows(draft: dict[str, Cand]) -> list[dict]:
    rows = []
    for f in FIELDS:
        c = draft.get(f)
        if c is None:
            rows.append({"参数": LABEL[f], "值": "—", "单位": "", "依据": "未提供", "状态": "缺失"})
        elif c.status == "unit_missing":
            rows.append({"参数": LABEL[f], "值": "—", "单位": "", "依据": c.raw, "状态": "缺单位"})
        elif c.status == "unit_unknown":
            rows.append({"参数": LABEL[f], "值": "—", "单位": c.unit,
                         "依据": c.raw, "状态": "单位暂不支持，需明确修改"})
        elif c.status == "conflict":
            rows.append({"参数": LABEL[f], "值": "两个来源不一致", "单位": "",
                         "依据": c.raw, "状态": "冲突"})
        else:
            rows.append({"参数": LABEL[f], "值": c.value, "单位": c.unit or "",
                         "依据": c.raw, "状态": "已识别"})
    return rows


def to_spec(draft: dict[str, Cand]) -> dict:
    """只有全部一致时才吐 spec。

    「孔心距边」不是 Manifest 的字段——它是**约定**：四角各一孔，孔心到两条边的距离都等于 margin。
    所以这里由确定性代码算出四个坐标，而不是让模型去"理解"。确认单上会把这条约定写明。
    """
    miss = missing(draft)
    if miss:
        raise IntakeError("还缺：" + "、".join(LABEL[m] for m in miss))
    L = float(draft["length"].value)
    W = float(draft["width"].value)
    d = float(draft["hole_d"].value)
    m = float(draft["margin"].value)
    if m <= 0:
        raise IntakeError("孔心距边必须大于 0。")
    if m - d / 2.0 < 0:
        raise IntakeError(f"孔心距边 {m:g} 小于孔半径 {d / 2:g}，孔会跑到板外。")
    hx, hy = L / 2.0 - m, W / 2.0 - m
    holes = [{"x": sx * hx, "y": sy * hy, "d": d} for sx in (-1, 1) for sy in (-1, 1)]
    return {
        "part": "plate",
        "name": "安装底板",
        "material": str(draft["material"].value),
        "qty": int(draft["qty"].value),
        "units": "mm",
        "length": L,
        "width": W,
        "thickness": float(draft["thickness"].value),
        "hole_d": d,
        "holes": holes,
        "note": f"四角通孔 Ø{d:g}，孔心距边 {m:g}",
    }


def source_digest(draft: dict[str, Cand]) -> str:
    """写进验收报告的"需求依据"：每个参数谁给的。"""
    parts = []
    for f in FIELDS:
        c = draft.get(f)
        if c and c.status == "ok":
            method = f"，{c.extractor}" if c.extractor else ""
            parts.append(f"{LABEL[f]}={c.value}{c.unit or ''}（{c.raw}，{c.source}{method}）")
    return "；".join(parts)
