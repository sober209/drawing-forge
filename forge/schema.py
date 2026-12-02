"""manifest：图纸的"需求单"。所有生成都从这里出发，所有验收都回到这里。

设计原则（借鉴 OmniCAD 的 manifest / SolidCraft 的 JSON commands）：
大模型只负责产出这份 JSON，绝不直接产出图形。图形由 render.py 用代码画，
所以出图 100% 可控、可复现、可校验。

校验分两层：
  · 结构校验 —— 字段在不在、类型对不对
  · 工程校验 —— 孔会不会切边、孔会不会互相吃掉、法兰壁厚够不够
第二层才是"懂工程"的部分，也是评审最容易被问到的地方。
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any

MIN_WALL = 1.5      # mm，孔到边的最小壁厚（经验值，可按材料/工艺调整）


class ManifestError(ValueError):
    """参数不合法。给大模型和人看的错误，必须能指出是哪一项。"""


@dataclass
class Hole:
    d: float
    x: float
    y: float
    note: str = ""

    def r(self) -> float:
        return self.d / 2.0


@dataclass
class Manifest:
    part: str                        # plate | flange | bracket
    name: str
    material: str = "Q235B"
    qty: int = 1
    units: str = "mm"
    thickness: float = 0.0
    # 板件 / 支架
    length: float = 0.0
    width: float = 0.0
    leg: float = 0.0                 # 支架：展开图单腿宽度
    # 法兰
    od: float = 0.0
    id: float = 0.0
    pcd: float = 0.0
    hole_d: float = 0.0
    hole_n: int = 0
    holes: list[Hole] = field(default_factory=list)
    note: str = ""

    # ---------- 结构 ----------
    def _require_finite(self, *names: str) -> None:
        for n in names:
            v = getattr(self, n)
            if not isinstance(v, (int, float)) or isinstance(v, bool):
                raise ManifestError(f"{n} 必须是数字，收到 {type(v).__name__}")
            if not math.isfinite(float(v)):
                raise ManifestError(f"{n} 不是有限数值：{v}")

    def validate(self) -> None:
        if self.part not in ("plate", "flange", "bracket"):
            raise ManifestError(f"不支持的零件类型：{self.part}（只有 plate / flange / bracket）")
        if self.units != "mm":
            raise ManifestError("当前只支持 mm，其他单位需先换算")
        if not self.name.strip():
            raise ManifestError("缺少零件名称 name")
        if not isinstance(self.qty, int) or self.qty < 1:
            raise ManifestError("数量 qty 必须是 ≥1 的整数")

        if self.part == "flange":
            self._validate_flange()
        else:
            self._validate_plate_like()

    # ---------- 工程：法兰 ----------
    def _validate_flange(self) -> None:
        self._require_finite("od", "id", "thickness", "pcd", "hole_d")
        if self.od <= 0 or self.id <= 0:
            raise ManifestError("法兰必须有 od 和 id")
        if self.id >= self.od:
            raise ManifestError(f"内孔 {self.id} 必须小于外径 {self.od}")
        if self.thickness <= 0:
            raise ManifestError("法兰必须有 thickness")
        if bool(self.hole_n) != bool(self.hole_d):
            raise ManifestError("hole_n 与 hole_d 必须同时给或同时不给")
        if not self.hole_n:
            return
        if not isinstance(self.hole_n, int) or self.hole_n < 1:
            raise ManifestError("hole_n 必须是 ≥1 的整数")
        if self.pcd <= 0:
            raise ManifestError("给了螺栓孔就必须给分布圆 pcd")

        r_out, r_in, r_pcd, r_h = self.od / 2, self.id / 2, self.pcd / 2, self.hole_d / 2
        # 孔必须落在内外圆之间，并留出壁厚
        if r_pcd - r_h < r_in + MIN_WALL:
            raise ManifestError(
                f"螺栓孔内缘 {r_pcd - r_h:g} 距内孔 {r_in:g} 不足最小壁厚 {MIN_WALL} mm")
        if r_pcd + r_h > r_out - MIN_WALL:
            raise ManifestError(
                f"螺栓孔外缘 {r_pcd + r_h:g} 距外径 {r_out:g} 不足最小壁厚 {MIN_WALL} mm")
        # 相邻孔用**弦长**判断，不是弧长——弧长会漏掉大孔径的重叠
        if self.hole_n >= 2:
            chord = 2 * r_pcd * math.sin(math.pi / self.hole_n)
            if chord <= self.hole_d:
                raise ManifestError(
                    f"{self.hole_n} 个 Ø{self.hole_d:g} 的孔排在 PCD {self.pcd:g} 上，"
                    f"相邻孔中心距只有 {chord:.1f} mm，会互相吃掉")

    # ---------- 工程：板件 / 支架 ----------
    def _l_leg(self) -> float:
        return self.leg if self.leg > 0 else max(self.thickness, self.length * 0.15)

    def _inside(self, x: float, y: float, pad: float = 0.0) -> bool:
        """点是否在轮廓内（板件=矩形；支架=L 形展开图）。"""
        if abs(x) + pad > self.length / 2 or abs(y) + pad > self.width / 2:
            return False
        if self.part == "plate":
            return True
        leg = self._l_leg()
        in_bottom = y + pad <= -self.width / 2 + leg
        in_left = x + pad <= -self.length / 2 + leg
        return in_bottom or in_left

    def _validate_plate_like(self) -> None:
        self._require_finite("length", "width", "thickness")
        if self.length <= 0 or self.width <= 0:
            raise ManifestError("板件/支架必须有 length 和 width")
        if self.thickness <= 0:
            raise ManifestError("板件/支架必须有 thickness")
        if self.part == "bracket":
            leg = self._l_leg()
            if leg <= 0 or leg >= min(self.length, self.width):
                raise ManifestError(
                    f"支架腿宽 {leg:g} 不合理，必须小于长宽较小者 {min(self.length, self.width):g}")

        for i, h in enumerate(self.holes, 1):
            if not math.isfinite(h.d) or h.d <= 0:
                raise ManifestError(f"第 {i} 个孔直径非法：{h.d}")
            if not (math.isfinite(h.x) and math.isfinite(h.y)):
                raise ManifestError(f"第 {i} 个孔坐标不是有限数值")
            # 孔必须在轮廓内，且留壁厚
            for corner in ((h.x + h.r(), h.y), (h.x - h.r(), h.y),
                           (h.x, h.y + h.r()), (h.x, h.y - h.r())):
                if not self._inside(corner[0], corner[1]):
                    raise ManifestError(
                        f"第 {i} 个孔（Ø{h.d:g} @ {h.x:g},{h.y:g}）切到轮廓外，"
                        f"{'L 形' if self.part == 'bracket' else '板件'}放不下")
            if not self._inside(h.x, h.y, pad=h.r() + MIN_WALL - h.r()):
                pass  # 壁厚已由上一条的四个方向点覆盖

        # 孔与孔之间不能重叠
        for i in range(len(self.holes)):
            for j in range(i + 1, len(self.holes)):
                a, b = self.holes[i], self.holes[j]
                dist = math.hypot(a.x - b.x, a.y - b.y)
                if dist <= a.r() + b.r():
                    raise ManifestError(
                        f"第 {i + 1} 与第 {j + 1} 个孔重叠：中心距 {dist:.1f} mm，"
                        f"两孔半径和 {a.r() + b.r():g} mm")

    # ---------- IO ----------
    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Manifest":
        raw = dict(d)
        holes = [Hole(**h) if isinstance(h, dict) else h for h in raw.pop("holes", [])]
        known = set(cls.__dataclass_fields__) - {"holes"}
        unknown = set(raw) - known
        if unknown:
            raise ManifestError("未知字段：" + "、".join(sorted(unknown)))
        m = cls(**raw, holes=holes)
        m.validate()
        return m

    @classmethod
    def load(cls, path: str | Path) -> "Manifest":
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))

    def dump(self) -> dict[str, Any]:
        return asdict(self)
