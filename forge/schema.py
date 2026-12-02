"""manifest：图纸的"需求单"。所有生成都从这里出发，所有验收都回到这里。

设计原则（借鉴 OmniCAD 的 manifest / SolidCraft 的 JSON commands）：
大模型只负责产出这份 JSON，绝不直接产出图形。图形由 render.py 用代码画，
所以出图 100% 可控、可复现、可校验。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any


class ManifestError(ValueError):
    """参数不合法。给大模型和人看的错误，必须能指出是哪一项。"""


@dataclass
class Hole:
    d: float                 # 直径 mm
    x: float                 # 圆心 x（板件：相对板中心；法兰：极坐标展开后的绝对坐标）
    y: float                 # 圆心 y
    note: str = ""           # 例如 "M8 通孔"

    def r(self) -> float:
        return self.d / 2.0


@dataclass
class Manifest:
    part: str                        # plate | flange | bracket
    name: str                        # 零件名称，画在标题栏，也进 BOM
    material: str = "Q235B"
    qty: int = 1
    units: str = "mm"
    thickness: float = 0.0
    # 板件 / 支架
    length: float = 0.0
    width: float = 0.0
    # 法兰
    od: float = 0.0
    id: float = 0.0
    pcd: float = 0.0
    hole_d: float = 0.0
    hole_n: int = 0
    holes: list[Hole] = field(default_factory=list)
    note: str = ""

    # ---------- 校验 ----------
    def validate(self) -> None:
        if self.part not in ("plate", "flange", "bracket"):
            raise ManifestError(f"不支持的零件类型：{self.part}（只有 plate / flange / bracket）")
        if self.units != "mm":
            raise ManifestError("当前只支持 mm，其他单位需先换算")
        if not self.name.strip():
            raise ManifestError("缺少零件名称 name")
        if self.qty < 1:
            raise ManifestError("数量 qty 必须 ≥ 1")

        if self.part == "flange":
            if self.od <= 0 or self.id <= 0:
                raise ManifestError("法兰必须有 od 和 id")
            if self.id >= self.od:
                raise ManifestError(f"内孔 {self.id} 必须小于外径 {self.od}")
            if self.thickness <= 0:
                raise ManifestError("法兰必须有 thickness")
            if self.hole_n and self.hole_d <= 0:
                raise ManifestError("给了 hole_n 却没给 hole_d")
            if self.hole_n and self.pcd <= 0:
                raise ManifestError("给了 hole_n 却没给 pcd")
            if self.pcd and not (self.id < self.pcd < self.od):
                raise ManifestError(
                    f"螺栓孔分布圆 pcd={self.pcd} 必须落在内孔 {self.id} 与外径 {self.od} 之间"
                )
            if self.hole_n and self.pcd:
                # 孔间壁厚必须为正，否则孔会互相吃掉
                import math
                arc = math.pi * self.pcd / max(self.hole_n, 1)
                if arc <= self.hole_d:
                    raise ManifestError(
                        f"{self.hole_n} 个 Ø{self.hole_d} 的孔排在 PCD {self.pcd} 上会互相重叠"
                    )
        else:
            if self.length <= 0 or self.width <= 0:
                raise ManifestError("板件/支架必须有 length 和 width")
            if self.thickness <= 0:
                raise ManifestError("板件/支架必须有 thickness")
            for i, h in enumerate(self.holes):
                if h.d <= 0:
                    raise ManifestError(f"第 {i + 1} 个孔直径非法")
                if abs(h.x) + h.r() > self.length / 2 + 1e-6 or abs(h.y) + h.r() > self.width / 2 + 1e-6:
                    raise ManifestError(
                        f"第 {i + 1} 个孔（Ø{h.d} @ {h.x},{h.y}）超出板件轮廓，会切边"
                    )

    # ---------- IO ----------
    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Manifest":
        raw = dict(d)
        holes = [Hole(**h) if isinstance(h, dict) else h for h in raw.pop("holes", [])]
        m = cls(**raw, holes=holes)
        m.validate()
        return m

    @classmethod
    def load(cls, path: str | Path) -> "Manifest":
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))

    def dump(self) -> dict[str, Any]:
        return asdict(self)


# 板件四周的孔：给一个常用布局生成器，省得手写坐标
def edge_holes(length: float, width: float, d: float, margin: float) -> list[Hole]:
    hx, hy = length / 2 - margin, width / 2 - margin
    return [Hole(d=d, x=x, y=y, note="角孔") for x in (-hx, hx) for y in (-hy, hy)]
