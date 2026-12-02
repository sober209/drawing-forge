"""OQA · 出图后的独立验收。

思路来自 OmniCAD 的 evidence-driven OQA，但有一处不同：
它的验收和图元生成在同一个包里，我们坚持**读图代码独立**——
因为"自己画的图自己说对"不算证据。

硬错误不可被高分抵消：任何一条 FAIL，这张图就不该进车间。
"""
from __future__ import annotations

from dataclasses import dataclass
from statistics import mean

from .extract import Facts
from .schema import Manifest

TOL = 0.5          # mm，图纸表达的精度足够；这是"可辩护的容差"
TOL_ANGLE = 0.02


@dataclass
class Check:
    name: str
    expected: str
    actual: str
    ok: bool
    severity: str = "hard"     # hard = 不进车间；soft = 提醒

    def as_dict(self) -> dict:
        return {"检查项": self.name, "要求": self.expected,
                "实测": self.actual, "结果": "通过" if self.ok else "不通过",
                "级别": "硬性" if self.severity == "hard" else "提示"}


def _near(a: float, b: float, tol: float = TOL) -> bool:
    return abs(a - b) <= tol


def _outline_bbox(f: Facts):
    xs, ys = [], []
    for pl in f.polylines:
        if pl["layer"].upper() == "OUTLINE":
            xs += [p[0] for p in pl["points"]]
            ys += [p[1] for p in pl["points"]]
    for c in f.outline_circles():
        xs += [c["x"] - c["r"], c["x"] + c["r"]]
        ys += [c["y"] - c["r"], c["y"] + c["r"]]
    if not xs:
        return None
    return min(xs), min(ys), max(xs), max(ys)


def _hole_centers(f: Facts) -> list[tuple[float, float, float]]:
    return [(c["x"], c["y"], c["r"] * 2) for c in f.hole_circles()]


def audit(m: Manifest, f: Facts) -> list[Check]:
    checks: list[Check] = []

    # ---------- 通用：标题栏信息 ----------
    title = {}
    texts = [t["content"].strip() for t in f.texts]
    for i, t in enumerate(texts):
        if t in ("零件名称", "材料", "数量") and i + 1 < len(texts):
            title.setdefault(t, texts[i + 1])

    if "零件名称" in title:
        checks.append(Check("零件名称", m.name, title["零件名称"],
                            m.name in title["零件名称"] or title["零件名称"] in m.name))
    else:
        checks.append(Check("零件名称", m.name, "标题栏未找到", False, "soft"))

    if "材料" in title:
        checks.append(Check("材料", m.material, title["材料"],
                            m.material.lower() in title["材料"].lower()))

    holes = _hole_centers(f)

    # ---------- 分零件核对 ----------
    if m.part == "plate":
        bb = _outline_bbox(f)
        if bb:
            w, h = bb[2] - bb[0], bb[3] - bb[1]
            checks.append(Check("板长", f"{m.length:g}", f"{w:.2f}", _near(w, m.length)))
            checks.append(Check("板宽", f"{m.width:g}", f"{h:.2f}", _near(h, m.width)))
        else:
            checks.append(Check("外形轮廓", "矩形", "未找到 OUTLINE 图层图元", False))

        checks.append(Check("孔数", str(len(m.holes)), str(len(holes)),
                            len(holes) == len(m.holes)))

        exp_d = sorted({round(h.d, 2) for h in m.holes})
        act_d = sorted({round(x[2], 2) for x in holes})
        checks.append(Check("孔径", " / ".join(f"Ø{d:g}" for d in exp_d),
                            " / ".join(f"Ø{d:g}" for d in act_d), exp_d == act_d))

        missing = []
        for h in m.holes:
            if not any(_near(h.x, x, 1.0) and _near(h.y, y, 1.0) for x, y, _ in holes):
                missing.append(f"({h.x:g},{h.y:g})")
        checks.append(Check("孔位", f"{len(m.holes)} 个位置", "全部命中" if not missing
                            else "缺失 " + " ".join(missing), not missing))

        checks.append(Check("板厚标注", f"{m.thickness:g} mm",
                            "已标注" if any(f"{m.thickness:g}" in t for t in texts) else "缺失",
                            any(f"{m.thickness:g}" in t for t in texts), "soft"))

    elif m.part == "flange":
        oc = f.outline_circles()
        ds = sorted(c["r"] * 2 for c in oc)
        if len(ds) >= 2:
            checks.append(Check("外径", f"Ø{m.od:g}", f"Ø{ds[-1]:.2f}", _near(ds[-1], m.od)))
            checks.append(Check("内孔", f"Ø{m.id:g}", f"Ø{ds[0]:.2f}", _near(ds[0], m.id)))
        else:
            checks.append(Check("法兰轮廓", "外圆+内孔", f"只找到 {len(ds)} 个轮廓圆", False))

        checks.append(Check("螺栓孔数", str(m.hole_n), str(len(holes)),
                            len(holes) == m.hole_n))
        if holes and m.hole_d:
            act_d = round(mean(x[2] for x in holes), 2)
            checks.append(Check("螺栓孔径", f"Ø{m.hole_d:g}", f"Ø{act_d:g}",
                                _near(act_d, m.hole_d)))
        if holes and m.pcd:
            cx = mean(x for x, _, _ in holes)
            cy = mean(y for _, y, _ in holes)
            act_pcd = 2 * mean(((x - cx) ** 2 + (y - cy) ** 2) ** 0.5 for x, y, _ in holes)
            checks.append(Check("分布圆 PCD", f"{m.pcd:g}", f"{act_pcd:.2f}",
                                _near(act_pcd, m.pcd, 1.0)))

    else:  # bracket
        bb = _outline_bbox(f)
        if bb:
            w, h = bb[2] - bb[0], bb[3] - bb[1]
            checks.append(Check("支架长", f"{m.length:g}", f"{w:.2f}", _near(w, m.length)))
            checks.append(Check("支架宽", f"{m.width:g}", f"{h:.2f}", _near(h, m.width)))
        checks.append(Check("孔数", str(len(m.holes)), str(len(holes)),
                            len(holes) == len(m.holes)))

    # ---------- 图纸卫生 ----------
    if "0" in [l.upper() for l in f.layers if l != "0"]:
        pass
    stray = [t for t in f.texts if t["layer"].upper() == "0"]
    checks.append(Check("图元归层", "无游离在 0 层的文字", f"{len(stray)} 条",
                        len(stray) == 0, "soft"))
    return checks


def summary(checks: list[Check]) -> dict:
    hard = [c for c in checks if c.severity == "hard"]
    failed = [c for c in checks if not c.ok]
    hard_failed = [c for c in hard if not c.ok]
    score = 100.0 if not checks else round(100.0 * sum(c.ok for c in checks) / len(checks), 1)
    return {
        "检查项": len(checks),
        "通过": len(checks) - len(failed),
        "不通过": len(failed),
        "硬性错误": len(hard_failed),
        "得分": score,
        "结论": "可交付" if not hard_failed else "不可交付（存在硬性错误）",
    }
