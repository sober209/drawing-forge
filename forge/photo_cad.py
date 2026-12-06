"""Calibrated single-view tracing and independent DXF fact comparison."""
from __future__ import annotations

import hashlib
import math
import tempfile
from pathlib import Path

import ezdxf

from .extract import extract
from .render import preview
from .vision import validate_geometry


class PhotoCadError(ValueError):
    pass


def calibrate(geometry: dict, first: int, second: int, millimeters: float, image_ratio: float = 1):
    shape = validate_geometry(geometry)
    vertices = shape["outline"]
    if (isinstance(first, bool) or isinstance(second, bool) or not isinstance(first, int)
            or not isinstance(second, int) or first == second or min(first, second) < 0
            or max(first, second) >= len(vertices)):
        raise PhotoCadError("请选择两个不同的轮廓点作为标定端点。")
    if not isinstance(millimeters, (int, float)) or not math.isfinite(millimeters) or not 0 < millimeters <= 100000:
        raise PhotoCadError("请填写已知的实际长度，单位为 mm。")
    if not isinstance(image_ratio, (int, float)) or not math.isfinite(image_ratio) or not .1 <= image_ratio <= 10:
        raise PhotoCadError("照片宽高比无效，请重新上传。")
    distance = math.dist((vertices[first][0], vertices[first][1] * image_ratio),
                         (vertices[second][0], vertices[second][1] * image_ratio))
    if distance < .002:
        raise PhotoCadError("标定端点过近，请选择更长的已知线段。")
    scale = millimeters / distance
    origin = vertices[0]
    outline = [[round((x-origin[0])*scale, 4), round((origin[1]-y)*image_ratio*scale, 4)] for x, y in vertices]
    holes = [{"x": round((h["x"]-origin[0])*scale, 4),
              "y": round((origin[1]-h["y"])*image_ratio*scale, 4), "r": round(h["r"]*scale, 4)}
             for h in shape["holes"]]
    if any(h["r"] <= 0 for h in holes):
        raise PhotoCadError("标定后的孔半径过小。")
    return {"outline": outline, "holes": holes, "calibration": {
        "first": first, "second": second, "length_mm": float(millimeters),
        "image_ratio": float(image_ratio), "mm_per_normalized_unit": scale}}


def _same_point(a, b, tolerance=.001):
    return math.dist(a, b) <= tolerance


def generate_and_check(calibrated: dict):
    """The reader uses the saved DXF only; it never trusts writer-side entity objects."""
    outline = calibrated["outline"]
    holes = calibrated["holes"]
    if len(outline) < 3 or any(not math.isfinite(v) for p in outline for v in p):
        raise PhotoCadError("轮廓数据无效，请重新核对。")
    doc = ezdxf.new("R2018")
    doc.header["$INSUNITS"] = 4
    for name, color in (("OUTLINE", 7), ("HOLE", 1)):
        doc.layers.add(name, color=color)
    model = doc.modelspace()
    model.add_lwpolyline(outline, close=True, dxfattribs={"layer": "OUTLINE"})
    for hole in holes:
        model.add_circle((hole["x"], hole["y"]), hole["r"], dxfattribs={"layer": "HOLE"})
    with tempfile.TemporaryDirectory(prefix="df_photo_") as directory:
        path = Path(directory) / "photo.dxf"
        doc.saveas(path)
        dxf = path.read_bytes()
        facts = extract(path)
        read_outline = [p for p in facts.polylines if p["layer"] == "OUTLINE"]
        read_holes = [c for c in facts.circles if c["layer"] == "HOLE"]
        checks = [
            ("单位为 mm", facts.insunits == 4),
            ("图层 OUTLINE / HOLE", "OUTLINE" in facts.layers and "HOLE" in facts.layers),
            ("单一闭合轮廓", len(read_outline) == 1 and bool(read_outline[0].get("closed")) if read_outline else False),
            ("轮廓顶点数量和坐标", len(read_outline) == 1 and len(read_outline[0]["points"]) == len(outline)
             and all(_same_point(a, b) for a, b in zip(read_outline[0]["points"], outline)) if read_outline else False),
            ("孔数量、圆心与半径", len(read_holes) == len(holes) and all(
                any(_same_point((c["x"], c["y"]), (h["x"], h["y"])) and abs(c["r"]-h["r"]) <= .001
                    for c in read_holes) for h in holes)),
            ("轮廓总包围盒", len(read_outline) == 1 and all(
                abs(a-b) <= .001 for a, b in zip(
                    (min(p[0] for p in read_outline[0]["points"]), min(p[1] for p in read_outline[0]["points"]),
                     max(p[0] for p in read_outline[0]["points"]), max(p[1] for p in read_outline[0]["points"])),
                    (min(p[0] for p in outline), min(p[1] for p in outline),
                     max(p[0] for p in outline), max(p[1] for p in outline)))) if read_outline else False),
        ]
        png = Path(preview(path, Path(directory) / "photo.png", dpi=120)).read_bytes()
    status = "本次检查全部通过" if all(ok for _, ok in checks) else "检查未通过"
    report = ("# 照片描图回读报告\n\n"
              f"结论：{status}（仅对 DXF 结构和已标定坐标）\n\n"
              f"DXF SHA-256：{hashlib.sha256(dxf).hexdigest()}\n\n"
              f"标定线段：轮廓点 {calibrated['calibration']['first']+1} 到 "
              f"{calibrated['calibration']['second']+1}，{calibrated['calibration']['length_mm']:g} mm\n\n"
              + "\n".join(f"- {'通过' if ok else '未通过'}：{name}" for name, ok in checks)
              + "\n\n未覆盖：照片透视误差、模型描边误差、其他未给定的真实尺寸、制造公差、多视图与装配关系。")
    return {"dxf": dxf, "png": png, "checks": checks, "status": status, "report": report,
            "sha256": hashlib.sha256(dxf).hexdigest()}
