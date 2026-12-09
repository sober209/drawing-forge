"""把 manifest 画成 DXF。

这一层是**确定性代码**：同样的 manifest 一定得到同样的图。大模型不参与。
尺寸标注手写（不用 DIMENSION / dimstyle），这样任何 CAD 和任何渲染器都能正确显示。
"""
from __future__ import annotations

import math
import threading
from datetime import date
from pathlib import Path

import ezdxf
from ezdxf.enums import TextEntityAlignment

from . import frame
from .schema import Manifest, ManifestError

LAYERS = {
    "OUTLINE": 7,   # 轮廓
    "HOLE": 1,      # 孔
    "CENTER": 4,    # 中心线
    "DIM": 3,       # 尺寸
    "TEXT": 7,      # 文字
    "TITLE": 8,     # 图框与标题栏
}

TICK = 2.0          # 尺寸线端部短划长度


def _new_doc():
    doc = ezdxf.new("R2018", setup=True)
    doc.header["$INSUNITS"] = 4      # 毫米
    doc.header["$MEASUREMENT"] = 1   # 公制
    # 线宽按制图层级：轮廓粗实线 0.50，其余细线 0.25（GB/T 4457.4 常用做法）
    for name, color in LAYERS.items():
        if name not in doc.layers:
            doc.layers.add(name, color=color,
                           lineweight=50 if name == "OUTLINE" else 25)
    return doc, doc.modelspace()


def _text(msp, s, x, y, h=3.5, layer="TEXT", align=TextEntityAlignment.LEFT):
    t = msp.add_text(s, height=h, dxfattribs={"layer": layer})
    t.set_placement((x, y), align=align)
    return t


def _center_marks(msp, x, y, r, pad=3.0):
    msp.add_line((x - r - pad, y), (x + r + pad, y), dxfattribs={"layer": "CENTER"})
    msp.add_line((x, y - r - pad), (x, y + r + pad), dxfattribs={"layer": "CENTER"})


def _dim(msp, p1, p2, base, angle=0):
    """手写线性尺寸：延伸线 + 尺寸线 + 端划 + 数字。"""
    (x1, y1), (x2, y2) = p1, p2
    bx, by = base

    if angle == 0:                                  # 水平
        msp.add_line((x1, y1), (x1, by), dxfattribs={"layer": "DIM"})
        msp.add_line((x2, y2), (x2, by), dxfattribs={"layer": "DIM"})
        msp.add_line((x1, by), (x2, by), dxfattribs={"layer": "DIM"})
        msp.add_line((x1, by - TICK), (x1, by + TICK), dxfattribs={"layer": "DIM"})
        msp.add_line((x2, by - TICK), (x2, by + TICK), dxfattribs={"layer": "DIM"})
        val = abs(x2 - x1)
        _text(msp, f"{val:g}", (x1 + x2) / 2, by + 1.2, h=4.0, layer="DIM",
              align=TextEntityAlignment.MIDDLE_CENTER)
    else:                                           # 竖直
        msp.add_line((x1, y1), (bx, y1), dxfattribs={"layer": "DIM"})
        msp.add_line((x2, y2), (bx, y2), dxfattribs={"layer": "DIM"})
        msp.add_line((bx, y1), (bx, y2), dxfattribs={"layer": "DIM"})
        msp.add_line((bx - TICK, y1), (bx + TICK, y1), dxfattribs={"layer": "DIM"})
        msp.add_line((bx - TICK, y2), (bx + TICK, y2), dxfattribs={"layer": "DIM"})
        val = abs(y2 - y1)
        _text(msp, f"{val:g}", bx - 2, (y1 + y2) / 2, h=4.0, layer="DIM",
              align=TextEntityAlignment.MIDDLE_RIGHT)
    return val


def _title_block(msp, m: Manifest, x0: float, y0: float):
    """标题栏 76 × 44：上面 4 行信息，最下一行日期 + 图号。"""
    w, row, foot = 76.0, 9.0, 8.0
    h = row * 4 + foot
    msp.add_lwpolyline([(x0, y0), (x0 + w, y0), (x0 + w, y0 + h), (x0, y0 + h)],
                       close=True, dxfattribs={"layer": "TITLE"})
    for i in range(1, 5):
        y = y0 + foot + row * i
        msp.add_line((x0, y), (x0 + w, y), dxfattribs={"layer": "TITLE"})
    msp.add_line((x0 + 26, y0), (x0 + 26, y0 + h), dxfattribs={"layer": "TITLE"})

    rows = [("零件名称", m.name), ("材料", m.material),
            ("数量", str(m.qty)), ("比例", "1:1")]
    for i, (k, v) in enumerate(rows):
        cy = y0 + foot + row * (3 - i) + row / 2 - 1.4
        _text(msp, k, x0 + 2, cy, h=3.0, layer="TITLE")
        _text(msp, v, x0 + 28, cy, h=3.0)

    _text(msp, f"日期 {date.today():%Y-%m-%d}", x0 + 1.5, y0 + 2.6, h=2.2, layer="TITLE")
    _text(msp, f"图号 DF-{m.part.upper()}-001", x0 + 27, y0 + 2.6, h=2.2, layer="TITLE")
    return x0, y0, w, h


def render_plate(msp, m: Manifest):
    L, W = m.length, m.width
    msp.add_lwpolyline(
        [(-L / 2, -W / 2), (L / 2, -W / 2), (L / 2, W / 2), (-L / 2, W / 2)],
        close=True, dxfattribs={"layer": "OUTLINE"},
    )
    for h in m.holes:
        msp.add_circle((h.x, h.y), h.r(), dxfattribs={"layer": "HOLE"})
        _center_marks(msp, h.x, h.y, h.r())

    _dim(msp, (-L / 2, -W / 2), (L / 2, -W / 2), (0, -W / 2 - 18))
    _dim(msp, (L / 2, -W / 2), (L / 2, W / 2), (L / 2 + 18, 0), angle=90)
    # 孔位基准尺寸：从左下角引到最靠边的孔（真实图纸不会只给一个总长总宽）
    if m.holes:
        xs = [h.x for h in m.holes]
        ys = [h.y for h in m.holes]
        _dim(msp, (-L / 2, -W / 2), (min(xs), min(ys)), (0, -W / 2 - 34))
        _dim(msp, (-L / 2, -W / 2), (min(xs), min(ys)), (L / 2 + 34, 0), angle=90)

    _text(msp, f"板厚 {m.thickness:g}", -L / 2, W / 2 + 10, h=4.5)
    _text(msp, _hole_label(m), -L / 2, W / 2 + 19, h=4.5)
    return


def render_flange(msp, m: Manifest):
    cx = cy = 0.0
    msp.add_circle((cx, cy), m.od / 2, dxfattribs={"layer": "OUTLINE"})
    msp.add_circle((cx, cy), m.id / 2, dxfattribs={"layer": "OUTLINE"})
    _center_marks(msp, cx, cy, m.od / 2, pad=6)

    if m.hole_n and m.hole_d:
        for i in range(m.hole_n):
            a = 2 * math.pi * i / m.hole_n + math.pi / 2
            x, y = cx + m.pcd / 2 * math.cos(a), cy + m.pcd / 2 * math.sin(a)
            msp.add_circle((x, y), m.hole_d / 2, dxfattribs={"layer": "HOLE"})
            _center_marks(msp, x, y, m.hole_d / 2, pad=2.5)
        c = msp.add_circle((cx, cy), m.pcd / 2, dxfattribs={"layer": "CENTER"})
        c.dxf.linetype = "DASHED"

    _dim(msp, (-m.od / 2, -m.od / 2), (m.od / 2, -m.od / 2), (0, -m.od / 2 - 22))
    _text(msp, f"Ø{m.od:g}", m.od / 2 + 8, 0, h=6)
    _text(msp, f"内孔 Ø{m.id:g}", m.od / 2 + 8, -9, h=4.5)
    if m.hole_n:
        _text(msp, f"{m.hole_n} × Ø{m.hole_d:g}  PCD {m.pcd:g}", m.od / 2 + 8, -18, h=4.5)
    _text(msp, f"厚度 {m.thickness:g} mm", m.od / 2 + 8, -27, h=4.5)


def render_bracket(msp, m: Manifest):
    L, W = m.length, m.width
    t = m._l_leg()          # 腿宽由 manifest 决定，不再凭 length*0.15 猜
    pts = [(-L / 2, -W / 2), (L / 2, -W / 2), (L / 2, -W / 2 + t),
           (-L / 2 + t, -W / 2 + t), (-L / 2 + t, W / 2), (-L / 2, W / 2)]
    msp.add_lwpolyline(pts, close=True, dxfattribs={"layer": "OUTLINE"})
    for h in m.holes:
        msp.add_circle((h.x, h.y), h.r(), dxfattribs={"layer": "HOLE"})
        _center_marks(msp, h.x, h.y, h.r())
    _dim(msp, (-L / 2, -W / 2), (L / 2, -W / 2), (0, -W / 2 - 18))
    _dim(msp, (L / 2, -W / 2), (L / 2, W / 2), (L / 2 + 18, 0), angle=90)
    _dim(msp, (-L / 2, -W / 2), (-L / 2 + t, -W / 2), (0, W / 2 + 12))
    _text(msp, f"料厚 {m.thickness:g}  腿宽 {t:g}", -L / 2, W / 2 + 24, h=4.5)
    _text(msp, _hole_label(m), -L / 2, W / 2 + 33, h=4.5)


def _hole_d(m: Manifest) -> float:
    return m.holes[0].d if m.holes else 0.0


def _hole_label(m: Manifest) -> str:
    """混合孔径时不能拿第一个孔代表全部（codex 指出的标注错误）。"""
    ds = sorted({round(h.d, 2) for h in m.holes})
    if not ds:
        return "无孔"
    if len(ds) == 1:
        return f"{len(m.holes)} × Ø{ds[0]:g}"
    return " / ".join(f"Ø{d:g}" for d in ds) + f"（共 {len(m.holes)} 孔）"


def _hole_rows(m: Manifest):
    """孔表要的行。法兰的螺栓孔是按 PCD 生成的，不在 m.holes 里，得单独算。"""
    from types import SimpleNamespace

    if m.part == "flange":
        if not (m.hole_n and m.hole_d):
            return []
        out = []
        for i in range(m.hole_n):
            a = 2 * math.pi * i / m.hole_n + math.pi / 2
            out.append(SimpleNamespace(d=m.hole_d,
                                       x=m.pcd / 2 * math.cos(a),
                                       y=m.pcd / 2 * math.sin(a)))
        return out
    return list(m.holes)


def build(m: Manifest, out_dxf: str | Path) -> Path:
    """出图：自动选择标准图幅，分别预留零件、标注、孔表和标题栏区域。

    零件先按 1:1 画在原点附近，量出真实外接框后再整体平移进绘图区居中——
    这样标注数值仍然是真实尺寸，不会因为排版而变。
    """
    from ezdxf import bbox as ezbbox

    doc, msp = _new_doc()
    n0 = len(msp)
    if m.part == "plate":
        render_plate(msp, m)
    elif m.part == "flange":
        render_flange(msp, m)
    else:
        render_bracket(msp, m)

    part = list(msp)[n0:]
    box = ezbbox.extents(part)
    holes = _hole_rows(m)
    # Measure annotations as well as geometry. Reserve a separate right-hand
    # column for the hole table; enlarge the sheet instead of scaling CAD units.
    sheet = None
    for name, sw, sh in (("A3", 420, 297), ("A2", 594, 420),
                         ("A1", 841, 594), ("A0", 1189, 841)):
        area = (30, 74, sw - 110 if holes else sw - 10, sh - 12)
        if (box.size.x + 8 <= area[2] - area[0]
                and box.size.y + 8 <= area[3] - area[1]
                and (not holes or 6.5 * (len(holes) + 1) + 12 <= sh - 31 - 74)):
            sheet = (name, sw, sh)
            break
    if sheet is None:
        raise ManifestError("含尺寸标注及孔表的图纸超出 A0 的 1:1 绘图区，请拆分图纸。")
    sheet_name, sheet_w, sheet_h = sheet
    ax0, ay0, ax1, ay1 = area
    dx = (ax0 + ax1) / 2 - (box.extmin.x + box.extmax.x) / 2
    dy = (ay0 + ay1) / 2 - (box.extmin.y + box.extmax.y) / 2
    for e in part:
        e.translate(dx, dy, 0)

    frame.draw_frame(msp, sheet_w, sheet_h, sheet_name)
    frame.draw_title(
        msp, m,
        number=f"DF-{m.part.upper()}-001",
        scale=frame.scale_label(m),
        version="A",
        designer="姚鸿韬",
        checker="—",
        reviewer="—",
        approver="—",
        x=sheet_w - 5 - frame.TITLE_W,
    )
    frame.draw_notes(msp)
    frame.draw_projection_symbol(msp, x=sheet_w - 5 - frame.TITLE_W - 34)
    frame.draw_hole_table(msp, holes, x=sheet_w - 98,
                          y=sheet_h - 31 - 6.5 * (len(holes) + 1))

    out = Path(out_dxf)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.saveas(out)
    return out


BUNDLED_FONT = Path(__file__).resolve().parent.parent / "assets" / "SourceHanSansCN-Regular.otf"

# 字体初始化只做一次，并加锁：Streamlit 每个 session 是一个线程，
# 共享进程内的 matplotlib rcParams 与 ezdxf 字体索引，并发初始化会打架。
_FONT_LOCK = threading.Lock()
_FONT_READY: tuple[str, str] | None = None


def _cjk_font() -> tuple[str, str]:
    """返回 (字体文件名, 字体族名)。每个进程只真正解析一次。

    优先用仓库里自带的思源黑体（OFL 授权，可随代码分发）——
    因为 Streamlit Cloud 的 Debian 镜像装不装得上中文字体是不确定的，
    把字体放进仓库，部署就不再依赖系统包。
    找不到自带字体时，退回本机系统字体。
    """
    global _FONT_READY
    if _FONT_READY is not None:
        return _FONT_READY

    with _FONT_LOCK:
        if _FONT_READY is not None:
            return _FONT_READY
        _FONT_READY = _resolve_cjk_font()
        return _FONT_READY


def _resolve_cjk_font() -> tuple[str, str]:
    from matplotlib import font_manager
    from matplotlib.font_manager import FontProperties

    if BUNDLED_FONT.exists():
        try:
            font_manager.fontManager.addfont(str(BUNDLED_FONT))
            family = FontProperties(fname=str(BUNDLED_FONT)).get_name()
            # ezdxf 有自己的字体索引，不认 matplotlib 的缓存。
            # 把 assets 目录加进它的扫描范围，DXF 样式里的字体名才能解析到。
            from ezdxf.fonts import fonts as ez_fonts
            ez_fonts.font_manager.build([str(BUNDLED_FONT.parent)])
            return BUNDLED_FONT.name, family
        except Exception:
            pass

    for name in ("Microsoft YaHei", "Noto Sans CJK SC", "Source Han Sans CN",
                 "WenQuanYi Zen Hei", "SimHei", "PingFang SC"):
        try:
            path = font_manager.findfont(name, fallback_to_default=False)
        except Exception:
            continue
        if path:
            return Path(path).name, name
    return "DejaVuSans.ttf", "DejaVu Sans"


def preview(dxf_path: str | Path, png_path: str | Path, dpi: int = 200) -> Path:
    """渲染 PNG 预览。用 matplotlib 后端，不需要装 AutoCAD。

    两个必须的修正：
      1. color_policy=BLACK —— DXF 里颜色 7 是"随背景"，matplotlib 会画成白线，
         在白底上等于消失。图纸预览就该是黑白的。
      2. 中文字体 —— ezdxf 默认字体没有汉字，标题栏会变成方框。
    """
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    font_file, family = _cjk_font()
    matplotlib.rcParams["font.family"] = "sans-serif"
    matplotlib.rcParams["font.sans-serif"] = [family, "DejaVu Sans"]
    matplotlib.rcParams["axes.unicode_minus"] = False

    from ezdxf.addons.drawing import RenderContext, Frontend
    from ezdxf.addons.drawing.matplotlib import MatplotlibBackend
    from ezdxf.addons.drawing.config import Configuration, ColorPolicy, BackgroundPolicy

    doc = ezdxf.readfile(str(dxf_path))
    if "CJK" not in doc.styles:
        doc.styles.add("CJK", font=font_file)
    for e in doc.modelspace():
        if e.dxftype() in ("TEXT", "MTEXT"):
            e.dxf.style = "CJK"


    from ezdxf import bbox as _bbox
    ext = _bbox.extents(doc.modelspace())
    if ext.has_data:
        w = max(ext.size.x, 1.0)
        h = max(ext.size.y, 1.0)
        pad = 0.01 * max(w, h)
        ax_xlim = (ext.extmin.x - pad, ext.extmax.x + pad)
        ax_ylim = (ext.extmin.y - pad, ext.extmax.y + pad)
    else:
        w, h, ax_xlim, ax_ylim = 420.0, 297.0, (0, 420), (0, 297)

    # 画布比 = 图纸比，避免正方形画布给横版图留下大片空白
    scale = 12.0 / max(w, h)
    fig = plt.figure(figsize=(w * scale, h * scale))
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_axis_off()
    ax.set_xlim(*ax_xlim)
    ax.set_ylim(*ax_ylim)
    ctx = RenderContext(doc)
    out = MatplotlibBackend(ax)
    config = Configuration(color_policy=ColorPolicy.BLACK,
                           background_policy=BackgroundPolicy.WHITE)
    Frontend(ctx, out, config=config).draw_layout(doc.modelspace(), finalize=True)
    ax.set_xlim(*ax_xlim)
    ax.set_ylim(*ax_ylim)
    fig.savefig(str(png_path), dpi=dpi, facecolor="white", bbox_inches=None)
    plt.close(fig)
    return Path(png_path)

