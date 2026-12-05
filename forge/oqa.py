"""OQA · 出图后的独立验收。

思路来自 OmniCAD 的 evidence-driven OQA，但有一处不同：
它的验收和图元生成在同一个包里，我们坚持**读图代码独立**——
因为"自己画的图自己说对"不算证据。

硬错误不可被高分抵消：任何一条 FAIL，这张图就不该进车间。

v2 修订（依据 codex 评审）：
  1. 法兰不再"取孔径平均"——逐孔比对，Ø10/Ø14 混装会立刻暴露；
  2. PCD 以**外圆圆心**为基准，整组孔平移能被查出来（旧版用孔群自身中心，恒等于 0 偏差）；
  3. 补同心度、均布角度、重复孔；
  4. 板厚改为精确匹配「板厚 6」，不再用 "6" 做子串搜索；
  5. 数量真的比对，缺证据算失败而不是跳过；
  6. 支架补轮廓存在性与"孔是否落在 L 形材料内"。

v3 修订（2026-12-05）：
  7. 尺寸容差不再硬编码：技术要求标了 GB/T 1804-f/m/c/v 时按表取值，
     未标注时回退 TOL/TOL_POS 程序默认值，并把依据写进报告的 tolerance_source。
  8. 标注 ↔ 几何内部一致性（_ann_checks）：标注值必须能在名义尺寸/实测几何
     里归因（硬性），关键尺寸必须有标注（提示）。
"""
from __future__ import annotations

from dataclasses import dataclass
from statistics import mean
import math

from .extract import Facts, _parse_title_block
from .schema import Manifest
from .tolerance import linear_tolerance

TOL = 0.5          # mm，程序默认容差（图纸未注明公差等级时的兜底）
TOL_POS = 1.0      # mm，孔位容差兜底
TOL_ANGLE_DEG = 0.5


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


def _tol(f: Facts, size_mm: float, fallback: float) -> float:
    """图纸标注了 GB/T 1804 等级就按表取 ±，否则用程序兜底。"""
    v = linear_tolerance(f.tol_grade, size_mm)
    return fallback if v is None else v


def _key_sizes(m: Manifest, f: Facts) -> list[tuple[str, float, float]]:
    """零件上必须有标注的关键尺寸：(名称, 名义值, 容差)。"""
    ks: list[tuple[str, float, float]] = []
    def add(name, v, fb):
        if v:
            ks.append((name, float(v), _tol(f, v, fb)))
    if m.part == "plate":
        add("板长", m.length, TOL)
        add("板宽", m.width, TOL)
    elif m.part == "flange":
        add("外径", m.od, TOL)
        add("内孔", m.id, TOL)
        add("螺栓孔径", m.hole_d, TOL)
        add("分布圆 PCD", m.pcd, TOL)
    else:
        add("支架长", m.length, TOL)
        add("支架宽", m.width, TOL)
        add("腿宽", m._l_leg(), TOL)
    for d in sorted({round(h.d, 2) for h in m.holes}):
        add("孔径", d, TOL)
    return ks


def _dim_candidates(m: Manifest, f: Facts) -> list[tuple[float, float]]:
    """每个标注值可以归因到的目标集合：(值, 容差)。"""
    out = [(v, t) for _, v, t in _key_sizes(m, f)]
    if m.part == "plate" and m.holes:
        L, W = m.length, m.width
        h = min(m.holes, key=lambda h: (h.x + L / 2) ** 2 + (h.y + W / 2) ** 2)
        dx, dy = abs(h.x + L / 2), abs(h.y + W / 2)
        out.append((dx, _tol(f, dx, TOL_POS)))
        out.append((dy, _tol(f, dy, TOL_POS)))
    return out


def _ann_checks(m: Manifest, f: Facts) -> list[Check]:
    """标注 ↔ 几何内部一致性（任务 3）：

    - 标注→几何（硬性）：每个标注值必须能在名义尺寸或实测几何里找到对应，
      标了一个几何里不存在的尺寸，就是图纸自相矛盾；
    - 几何→标注（提示）：每个关键尺寸必须有标注，缺标注是提示级问题。
    """
    out: list[Check] = []
    cands = _dim_candidates(m, f)
    orphans = [v for v in f.label_values
               if not any(_near(v, c, tol) for c, tol in cands)]
    out.append(Check("标注一致", "每个尺寸标注都能在几何/要求里找到对应",
                     "全部可归因" if not orphans else f"异常标注 {' '.join(f'{v:g}' for v in orphans)}",
                     not orphans, "hard"))
    for name, val, tol in _key_sizes(m, f):
        if not any(_near(v, val, tol) for v in f.label_values):
            out.append(Check("标注缺失", f"{name} 应有尺寸标注",
                             "未找到对应标注", False, "soft"))
    return out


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
    """孔的圆心，**归一化到轮廓中心**。

    图在 A3 图幅里是居中摆放的，坐标已经不是以零件中心为原点；
    外部上传的 DXF 更是随便放在哪。所以位置类检查必须与绝对坐标无关，
    只跟"孔相对轮廓中心在哪"有关。
    """
    bb = _outline_bbox(f)
    cx = (bb[0] + bb[2]) / 2 if bb else 0.0
    cy = (bb[1] + bb[3]) / 2 if bb else 0.0
    return [(c["x"] - cx, c["y"] - cy, c["r"] * 2) for c in f.hole_circles()]


def _title(f: Facts) -> dict[str, str]:
    """标题栏是「左标签 + 同基线靠右的值」。

    旧实现按"出现顺序取下一个文字"配对，标题栏一加字段（设计/校对/审核/版本）
    就会配错。改成空间配对：同一个 y 行、位于标签右侧、x 最近的那条。
    """
    return _parse_title_block(f.texts)


def audit(m: Manifest, f: Facts) -> list[Check]:
    checks: list[Check] = []
    title = _title(f)
    texts = [t["content"].strip() for t in f.texts]
    holes = _hole_centers(f)

    # ---------- 通用：标题栏 ----------
    if "零件名称" in title:
        checks.append(Check("零件名称", m.name, title["零件名称"],
                            m.name in title["零件名称"] or title["零件名称"] in m.name))
    else:
        checks.append(Check("零件名称", m.name, "标题栏未找到", False))

    if "材料" in title:
        checks.append(Check("材料", m.material, title["材料"],
                            m.material.lower() in title["材料"].lower()))
    else:
        checks.append(Check("材料", m.material, "标题栏未找到", False))

    if "数量" in title:
        try:
            act_qty = int(float(title["数量"]))
            checks.append(Check("数量", str(m.qty), str(act_qty), act_qty == m.qty))
        except ValueError:
            checks.append(Check("数量", str(m.qty), title["数量"], False))
    else:
        checks.append(Check("数量", str(m.qty), "标题栏未找到", False))

    # ---------- 分零件核对 ----------
    if m.part == "plate":
        checks += _audit_plate(m, f, holes, texts)
    elif m.part == "flange":
        checks += _audit_flange(m, f, holes)
    else:
        checks += _audit_bracket(m, f, holes)

    # ---------- 标注 ↔ 几何一致性 ----------
    checks += _ann_checks(m, f)

    # ---------- 图纸卫生 ----------
    stray = [t for t in f.texts if t["layer"].upper() == "0"]
    checks.append(Check("图元归层", "无游离在 0 层的文字", f"{len(stray)} 条",
                        len(stray) == 0, "soft"))
    return checks


# ---------------------------------------------------------------- plate
def _audit_plate(m: Manifest, f: Facts, holes, texts) -> list[Check]:
    out: list[Check] = []
    bb = _outline_bbox(f)
    if bb:
        w, h = bb[2] - bb[0], bb[3] - bb[1]
        out.append(Check("板长", f"{m.length:g}", f"{w:.2f}",
                         _near(w, m.length, _tol(f, m.length, TOL))))
        out.append(Check("板宽", f"{m.width:g}", f"{h:.2f}",
                         _near(h, m.width, _tol(f, m.width, TOL))))
    else:
        out.append(Check("外形轮廓", "矩形", "未找到 OUTLINE 图层图元", False))

    out.append(Check("孔数", str(len(m.holes)), str(len(holes)),
                     len(holes) == len(m.holes)))

    exp_d = sorted({round(h.d, 2) for h in m.holes})
    act_d = sorted({round(x[2], 2) for x in holes})
    out.append(Check("孔径", " / ".join(f"Ø{d:g}" for d in exp_d),
                     " / ".join(f"Ø{d:g}" for d in act_d), exp_d == act_d))

    missing = [f"({h.x:g},{h.y:g})" for h in m.holes
               if not any(_near(h.x, x, _tol(f, h.x, TOL_POS))
                          and _near(h.y, y, _tol(f, h.y, TOL_POS)) for x, y, _ in holes)]
    out.append(Check("孔位", f"{len(m.holes)} 个位置",
                     "全部命中" if not missing else "缺失 " + " ".join(missing), not missing))

    # 板厚：精确匹配「板厚 6」，不用子串
    thick_ok = any(t in (f"板厚 {m.thickness:g}", f"厚度 {m.thickness:g}") for t in texts)
    out.append(Check("板厚标注", f"板厚 {m.thickness:g}", "已标注" if thick_ok else "缺失",
                     thick_ok, "soft"))
    return out


# ---------------------------------------------------------------- flange
def _audit_flange(m: Manifest, f: Facts, holes) -> list[Check]:
    out: list[Check] = []
    oc = f.outline_circles()
    if len(oc) < 2:
        out.append(Check("法兰轮廓", "外圆 + 内孔", f"只找到 {len(oc)} 个轮廓圆", False))
        return out

    outer = max(oc, key=lambda c: c["r"])
    inner = min(oc, key=lambda c: c["r"])
    out.append(Check("外径", f"Ø{m.od:g}", f"Ø{outer['r'] * 2:.2f}",
                     _near(outer["r"] * 2, m.od, _tol(f, m.od, TOL))))
    out.append(Check("内孔", f"Ø{m.id:g}", f"Ø{inner['r'] * 2:.2f}",
                     _near(inner["r"] * 2, m.id, _tol(f, m.id, TOL))))

    # 同心度
    center_off = math.hypot(outer["x"] - inner["x"], outer["y"] - inner["y"])
    out.append(Check("内外圆同心", "0（同一圆心）", f"{center_off:.2f} mm",
                     center_off <= TOL))

    out.append(Check("螺栓孔数", str(m.hole_n), str(len(holes)),
                     len(holes) == m.hole_n))
    if not holes:
        return out

    # 逐孔直径：不再取平均
    bad_d = [f"({x:.0f},{y:.0f})Ø{d:g}" for x, y, d in holes
             if not _near(d, m.hole_d, _tol(f, m.hole_d, TOL))]
    out.append(Check("螺栓孔径", f"Ø{m.hole_d:g}",
                     "全部一致" if not bad_d else "异常 " + " ".join(bad_d), not bad_d))

    # 逐孔半径：以**轮廓中心**（holes 已归一化到 0,0）为基准，整组平移会被抓到
    radii = [math.hypot(x, y) for x, y, _ in holes]
    worst_i = max(range(len(radii)), key=lambda i: abs(radii[i] - m.pcd / 2))
    worst = radii[worst_i]
    wx, wy, _ = holes[worst_i]
    out.append(Check(
        "分布圆 PCD", f"{m.pcd:g}（半径 {m.pcd / 2:g}）",
        f"最差孔 ({wx:.1f},{wy:.1f}) 半径 {worst:.2f}",
        _near(worst, m.pcd / 2, _tol(f, m.pcd / 2, TOL))))

    # 均布角度
    if m.hole_n >= 3 and len(holes) >= 3:
        angles = sorted(math.degrees(math.atan2(y, x)) % 360
                        for x, y, _ in holes)
        gaps = [(angles[(i + 1) % len(angles)] - angles[i]) % 360 for i in range(len(angles))]
        step = 360.0 / m.hole_n
        bad_gap = max(abs(g - step) for g in gaps)
        out.append(Check("孔均布", f"间隔 {step:.1f}°", f"最大偏差 {bad_gap:.2f}°",
                         bad_gap <= TOL_ANGLE_DEG, "soft"))

    # 重复孔
    dup = []
    for i in range(len(holes)):
        for j in range(i + 1, len(holes)):
            if math.hypot(holes[i][0] - holes[j][0], holes[i][1] - holes[j][1]) < m.hole_d / 2:
                dup.append(f"{i + 1}/{j + 1}")
    out.append(Check("重复孔", "无", "无" if not dup else "重复 " + " ".join(dup), not dup))
    return out


# ---------------------------------------------------------------- bracket
def _audit_bracket(m: Manifest, f: Facts, holes) -> list[Check]:
    out: list[Check] = []
    bb = _outline_bbox(f)
    if not bb:
        out.append(Check("支架轮廓", "L 形展开图", "未找到 OUTLINE 图层图元", False))
    else:
        w, h = bb[2] - bb[0], bb[3] - bb[1]
        out.append(Check("支架长", f"{m.length:g}", f"{w:.2f}",
                         _near(w, m.length, _tol(f, m.length, TOL))))
        out.append(Check("支架宽", f"{m.width:g}", f"{h:.2f}",
                         _near(h, m.width, _tol(f, m.width, TOL))))

    out.append(Check("孔数", str(len(m.holes)), str(len(holes)),
                     len(holes) == len(m.holes)))

    # 孔必须落在 L 形材料内（用 manifest 的几何，检查"图纸本身合不合理"）
    outside = [f"({x:.0f},{y:.0f})" for x, y, _ in holes if not m._inside(x, y, pad=0.0)]
    out.append(Check("孔在材料内", "全部落在 L 形腿内",
                     "全部在内" if not outside else "悬空 " + " ".join(outside), not outside))
    return out


def summary(checks: list[Check], facts: Facts | None = None) -> dict:
    hard = [c for c in checks if c.severity == "hard"]
    failed = [c for c in checks if not c.ok]
    hard_failed = [c for c in hard if not c.ok]
    score = 100.0 if not checks else round(100.0 * sum(c.ok for c in checks) / len(checks), 1)
    tol_src = facts.tol_grade_source if facts is not None and facts.tol_grade_source else "程序默认 ±0.5mm（图纸未注明公差等级）"
    return {
        "检查项": len(checks),
        "通过": len(checks) - len(failed),
        "不通过": len(failed),
        "硬性错误": len(hard_failed),
        "得分": score,
        "结论": ("检查未通过（存在硬性错误）" if hard_failed
                 else "存在提示，未发现硬性错误" if failed
                 else "本次检查全部通过"),
        "tolerance_source": tol_src,
        "未覆盖项": "凸台/倒角/形位公差/表面粗糙度/三维装配——当前版本不支持，报告中不得视为已验收；尺寸标注只校验可归因的线性值与直径",
    }
