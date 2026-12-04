"""GB/T 1804-2000 未注公差（线性尺寸）数据。v 级在 0.5-3 段无规定。"""
from __future__ import annotations

_SEGMENTS = ((0.5, 3), (3, 6), (6, 30), (30, 120),
             (120, 400), (400, 1000), (1000, 2000), (2000, 4000))
_VALUES = {
    "m": (0.05, 0.1, 0.2, 0.3, 0.5, 0.8, 1.2, 2.0),
    "f": (0.05, 0.05, 0.1, 0.15, 0.2, 0.3, 0.5, 0.8),
    "c": (0.1, 0.15, 0.3, 0.5, 0.8, 1.2, 2.0, 3.0),
    "v": (None, 0.3, 0.5, 1.0, 1.5, 2.5, 4.0, 6.0),
}


def _index(size_mm: float) -> int | None:
    if size_mm < 0.5 or size_mm > 4000:
        return None
    for i, (_, upper) in enumerate(_SEGMENTS):
        if size_mm <= upper:  # 端点归入较小尺寸段
            return i
    return None


def linear_tolerance(grade: str, size_mm: float) -> float | None:
    """返回指定等级和尺寸的 ±线性公差（mm），无规定时返回 None。"""
    if not isinstance(grade, str):
        return None
    values = _VALUES.get(grade.lower())
    idx = _index(size_mm)
    return None if values is None or idx is None else values[idx]


def describe(grade: str, size_mm: float) -> str:
    """说明采用的标准段；缺等级、越界或无规定时给出原因。"""
    idx = _index(size_mm)
    if not isinstance(grade, str) or grade.lower() not in _VALUES:
        return "未注明公差等级，使用程序默认值"
    if idx is None:
        return f"GB/T 1804-{grade.lower()}（尺寸 {size_mm:g}mm 超出表格范围）"
    value = _VALUES[grade.lower()][idx]
    lo, hi = _SEGMENTS[idx]
    if value is None:
        return f"GB/T 1804-{grade.lower()}（{lo:g}-{hi:g} 段无规定）"
    label = f"{lo:g}-{hi:g}" if idx == 0 else f">{lo:g}-{hi:g}"
    return f"GB/T 1804-{grade.lower()}（{label} 段 ±{value:g}mm）"
