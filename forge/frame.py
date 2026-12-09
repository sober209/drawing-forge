"""图纸框架：A3 图幅、图框、标题栏、技术要求、孔表、投影法符号。

为什么单独一层：图框和标题栏是**工程语言**，不是装饰。
车间拿到一张图，第一眼看的是：什么图幅、谁设计的、哪一版、比例多少、材料数量对不对、
技术要求写了没有。缺这些，图纸再准也不能直接投产。

所有坐标单位都是毫米，1:1 绘制；生成器按包含标注和孔表的范围选择标准图幅。
"""
from __future__ import annotations

import math
from datetime import date

from ezdxf.enums import TextEntityAlignment

# A3 横向 420 × 297，装订边 25，其余 5
SHEET_W, SHEET_H = 420.0, 297.0
FRAME = (25.0, 5.0, 415.0, 292.0)          # 内框 x0, y0, x1, y1

TITLE_W, TITLE_H = 180.0, 64.0
TITLE_X0 = FRAME[2] - TITLE_W              # 235
TITLE_Y0 = FRAME[1]                        # 5

# 绘图区：标题栏上方，留 5mm 间隙
AREA = (FRAME[0] + 5, TITLE_Y0 + TITLE_H + 5, FRAME[2] - 5, FRAME[3] - 5)

PROJECTION = "第一角投影"                    # GB 标准常用；符号画在标题栏上方

NOTES = [
    "1. 未注圆角 R2，未注倒角 C1。",
    "2. 未注尺寸公差按 GB/T 1804-m。",
    "3. 孔位公差 ±0.2 mm，孔距累积误差 ±0.3 mm。",
    "4. 去除毛刺、飞边，锐边倒钝。",
    "5. 材料不得有裂纹、夹层、明显锈蚀。",
    "6. 表面处理：发黑（或按客户图纸要求）。",
    "7. 首件需三坐标检测，出具检测报告。",
]


def _txt(msp, s, x, y, h=3.0, layer="TITLE", align=TextEntityAlignment.LEFT):
    t = msp.add_text(s, height=h, dxfattribs={"layer": layer})
    t.set_placement((x, y), align=align)
    return t


def _box(msp, x0, y0, x1, y1, layer="TITLE"):
    msp.add_lwpolyline([(x0, y0), (x1, y0), (x1, y1), (x0, y1)],
                       close=True, dxfattribs={"layer": layer})


def _hline(msp, x0, x1, y, layer="TITLE"):
    msp.add_line((x0, y), (x1, y), dxfattribs={"layer": layer})


def _vline(msp, x, y0, y1, layer="TITLE"):
    msp.add_line((x, y0), (x, y1), dxfattribs={"layer": layer})


def draw_frame(msp, sheet_w=SHEET_W, sheet_h=SHEET_H, sheet_name="A3"):
    """指定标准图幅的图框与分区。外框细线，内框粗线（0.5）。"""
    border = (FRAME[0], FRAME[1], sheet_w - 5, sheet_h - 5)
    _box(msp, 0, 0, sheet_w, sheet_h)
    _box(msp, *border)
    # 图幅代号与分区刻度（每 50mm 一格，A3 常用七列五行）；刻度画在图框内侧
    _txt(msp, sheet_name, 3, border[3] - 12, h=5)
    for i, y in enumerate(range(int(border[1]) + 50, int(border[3]), 50), start=1):
        _txt(msp, str(i), FRAME[0] - 8, y, h=3.5)
        _txt(msp, str(i), border[2] + 2, y, h=3.5)
    for i, x in enumerate(range(int(border[0]) + 50, int(border[2]), 50), start=1):
        _txt(msp, chr(64 + i), x, border[3] - 4, h=3.5)
        _txt(msp, chr(64 + i), x, FRAME[1] + 1.5, h=3.5)


def _cell(msp, x, y, w, h, label, value, value_h=3.2, label_h=2.6):
    """一个格：左标签 + 右值，**同一基线**。

    同一基线不是排版偏好：读图程序（extract / oqa）靠"同一行、更靠右"配对键值，
    标签和值差一个像素都会配不上，BOM 就取不到材料。
    """
    _box(msp, x, y, x + w, y + h)
    ty = y + h / 2 - 1.2
    if label:
        _txt(msp, label, x + 1.5, ty, h=label_h)
    if value:
        # 值右对齐到格右边界：既不会压住标签，也保证"值在标签右侧"（读图程序靠这个配对）
        _txt(msp, value, x + w - 2.0, ty, h=value_h,
             align=TextEntityAlignment.RIGHT)


def draw_title(msp, m, number: str, scale: str = "1:1", version: str = "A",
               designer: str = "姚鸿韬", checker: str = "—",
               approver: str = "—", reviewer: str = "—", x=None):
    """标题栏：设计/校对/审核/批准 + 版本 + 日期 + 图号 + 比例 + 单位 + 材料 + 数量。"""
    x0, y0 = TITLE_X0 if x is None else x, TITLE_Y0
    _box(msp, x0, y0, x0 + TITLE_W, y0 + TITLE_H)

    # 行 D：责任链
    y = y0
    cw = TITLE_W / 4
    for i, (k, v) in enumerate([("设计", designer), ("校对", checker),
                                ("审核", reviewer), ("批准", approver)]):
        _cell(msp, x0 + cw * i, y, cw, 16, k, v, label_h=2.4, value_h=3.0)

    # 行 C：版本 / 日期 / 图号
    y = y0 + 16
    _cell(msp, x0, y, 36, 16, "版本", version, label_h=2.4, value_h=3.0)
    _cell(msp, x0 + 36, y, 56, 16, "日期", f"{date.today():%Y-%m-%d}", label_h=2.4, value_h=3.0)
    _cell(msp, x0 + 92, y, 88, 16, "图号", number, label_h=2.4, value_h=3.0)

    # 行 B：比例 / 单位 / 数量 / 材料
    y = y0 + 32
    _cell(msp, x0, y, 36, 16, "比例", scale, label_h=2.4, value_h=3.0)
    _cell(msp, x0 + 36, y, 36, 16, "单位", "mm", label_h=2.4, value_h=3.0)
    _cell(msp, x0 + 72, y, 36, 16, "数量", str(m.qty), label_h=2.4, value_h=3.0)
    _cell(msp, x0 + 108, y, 72, 16, "材料", m.material, label_h=2.4, value_h=3.0)

    # 行 A：零件名称（最大格）
    y = y0 + 48
    _box(msp, x0, y, x0 + TITLE_W, y + 16)
    _txt(msp, "零件名称", x0 + 1.5, y + 5.0, h=2.6)
    _txt(msp, m.name, x0 + 26, y + 5.0, h=6.0)


def draw_notes(msp, x=None, y=None):
    """技术要求。放在标题栏左侧的空白区。"""
    x = 30.0 if x is None else x
    y = TITLE_Y0 + TITLE_H - 4 if y is None else y
    _txt(msp, "技术要求", x, y, h=4.0)
    for i, line in enumerate(NOTES, start=1):
        _txt(msp, line, x, y - i * 5.4, h=3.0)


def draw_projection_symbol(msp, x=None, y=None):
    """第一角投影符号：一个锥台的两视图（左圆右梯形）。"""
    x = TITLE_X0 - 34 if x is None else x
    y = TITLE_Y0 + TITLE_H / 2 if y is None else y
    msp.add_circle((x, y), 4.5, dxfattribs={"layer": "TITLE"})
    msp.add_circle((x, y), 2.2, dxfattribs={"layer": "TITLE"})
    pts = [(x + 12, y - 4.5), (x + 22, y - 2.4), (x + 22, y + 2.4), (x + 12, y + 4.5)]
    msp.add_lwpolyline(pts, close=True, dxfattribs={"layer": "TITLE"})
    msp.add_line((x + 17, y), (x + 22, y), dxfattribs={"layer": "CENTER"})
    _txt(msp, PROJECTION, x - 6, y - 9, h=2.4)


def draw_hole_table(msp, holes, x=None, y=None, title="孔表"):
    """孔表：编号 / 直径 / X / Y。比在图上堆满尺寸线更清楚，也是车间要的。

    holes 的元素只要有 .d / .x / .y 三个属性即可（Manifest 的 Hole 或简易对象）。
    """
    holes = [h for h in holes if getattr(h, "d", 0)]
    if not holes:
        return
    row_h = 6.5
    w = (18.0, 22.0, 24.0, 24.0)
    x = FRAME[2] - 5 - sum(w) if x is None else x
    y = FRAME[3] - 26 - row_h * (len(holes) + 1) if y is None else y
    total_w = sum(w)

    _box(msp, x, y, x + total_w, y + row_h * (len(holes) + 1))
    _txt(msp, title, x + 1.5, y + row_h * (len(holes) + 1) + 2, h=3.6)

    cx = x
    heads = ("孔号", "直径", "X", "Y")
    for i, (head, cw) in enumerate(zip(heads, w)):
        _txt(msp, head, cx + 1.2, y + (len(holes)) * row_h + 1.8, h=2.6)
        if i:
            _vline(msp, cx, y, y + row_h * (len(holes) + 1))
        cx += cw

    for r, h_ in enumerate(holes):
        ry = y + (len(holes) - 1 - r) * row_h
        vals = (f"H{r + 1}", f"Ø{h_.d:g}", f"{h_.x:.1f}", f"{h_.y:.1f}")
        cx = x
        for v, cw in zip(vals, w):
            _txt(msp, v, cx + 1.2, ry + 1.8, h=2.8)
            cx += cw
        _hline(msp, x, x + total_w, ry)


def scale_label(m: "object") -> str:
    """采用更大图幅容纳标注，几何始终保持 1:1。"""
    return "1:1"


def part_extent(m) -> tuple[float, float]:
    if m.part == "flange":
        return m.od, m.od
    return m.length, m.width


def fits(m) -> bool:
    w, h = part_extent(m)
    return w <= (AREA[2] - AREA[0]) and h <= (AREA[3] - AREA[1])
