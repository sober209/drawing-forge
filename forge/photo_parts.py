"""Confirmed label mapping, deterministic CAD compilation and file-only readback.

Labels near an image edge are suggestions, never silently adopted as dimensions.
Only user-confirmed roles are executable; one uniform scale prevents stretching.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import io
import json
import math
import re
import tempfile
from pathlib import Path

import ezdxf
from PIL import Image

from . import outline, vision
from .render import build, preview
from .schema import Manifest

THRESHOLDS = {"diameter_mm": .01, "dimension_relative": .01, "ratio_relative": .03}


class PhotoPartsError(ValueError):
    pass


def number(raw):
    match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*(?:mm|毫米)?\s*", raw)
    if not match or float(match[1]) <= 0:
        raise PhotoPartsError(f"「{raw}」不是明确的正数尺寸，请确认参数及单位。")
    return float(match[1])


def evidence(parameter, value, source, projection, confirmed=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
        raise PhotoPartsError(f"{parameter}需要有限正数。")
    if not source.strip():
        raise PhotoPartsError("尺寸必须带原文或用户确认来源。")
    return {"parameter": parameter, "value": float(value), "source": source,
            "view": projection, "confirmed": bool(confirmed)}


def label_mapping(view, assignments):
    """Explicit label index -> parameter mapping; no size/order-based guessing."""
    result = []
    for parameter, index in assignments.items():
        if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < len(view["labels"]):
            raise PhotoPartsError(f"{parameter}未选择有效标注。")
        raw = view["labels"][index]["raw"]
        token = re.sub(r"^(?:\d+\s*[-×x]\s*)?[ØøΦφ]|^R", "", raw.strip())
        result.append(evidence(parameter, number(token), "标注 " + raw, view["projection"], True))
    return result


def prepare(data, drawing_facts):
    facts = vision.validate_drawing_facts({"views": drawing_facts["views"]})
    with Image.open(io.BytesIO(data)) as source:
        image = source.convert("RGB")
    views = []
    for view in facts["views"]:
        x0,y0,x1,y1 = view["box"]
        crop = image.crop((math.floor(x0*image.width), math.floor(y0*image.height),
                           math.ceil(x1*image.width), math.ceil(y1*image.height)))
        out=io.BytesIO();crop.save(out,"PNG");png=out.getvalue()
        item = {**view, "png": png, "trace": None, "error": ""}
        try:
            item["trace"] = outline.trace(png)
        except outline.OutlineError as error:
            item["error"] = str(error)
        views.append(item)
    return views


def compile_trace(traced, dimensions, *, classification_confirmed=False, circle_indices=(), polygon_indices=(), circle_dimensions=None):
    dimensions = deepcopy(dimensions)
    by_name = {d["parameter"]: d for d in dimensions}
    if len(by_name)!=len(dimensions):
        raise PhotoPartsError("同一参数出现多个依据，请先解决冲突。")
    if not all(d.get("confirmed") is True and d.get("source") for d in dimensions):
        raise PhotoPartsError("请确认每项尺寸的标注来源与实际含义。")
    if not {"width", "height"} <= by_name.keys():
        raise PhotoPartsError("缺少同一视图的总宽和总高依据；请从标注选择或手动补充，不跨视图拼尺寸。")
    if not classification_confirmed:
        raise PhotoPartsError("内部闭合区域可能是台阶或隐藏线，请先确认哪些才是真实孔。")
    width,height=by_name["width"]["value"],by_name["height"]["value"]
    if not all(isinstance(v,(int,float)) and math.isfinite(v) and v>0 for v in (width,height)):
        raise PhotoPartsError("总宽和总高必须是有限正数。")
    x0,y0,x1,y1=traced["bbox_px"]
    scale=width/(x1-x0)
    convert=lambda p:[(p[0]-x0)*scale,(y1-p[1])*scale]
    if not isinstance(classification_confirmed,bool) or classification_confirmed is not True:
        raise PhotoPartsError("孔分类必须显式确认。")
    for indices, candidates in ((circle_indices,traced['holes']),(polygon_indices,traced['polygon_holes'])):
        if len(set(indices))!=len(indices) or any(isinstance(i,bool) or not isinstance(i,int) or i<0 or i>=len(candidates) for i in indices):
            raise PhotoPartsError("孔候选编号无效或重复，请重新核对。")
    circles=[]
    for i in circle_indices:
        h=traced["holes"][i];x,y=convert([h["x"],h["y"]])
        diameter=2*h["r"]*scale
        assigned=(circle_dimensions or {}).get(i)
        if assigned:
            if assigned.get('confirmed') is not True or not assigned.get('source') or not math.isfinite(assigned['value']) or assigned['value']<=0:
                raise PhotoPartsError("圆直径标注尚未确认。")
            diameter=assigned['value'];dimensions.append(deepcopy(assigned))
        circles.append({"x":x,"y":y,"d":diameter,"source":assigned['source'] if assigned else '代码像素轮廓，经用户标定'})
    polygons=[[convert(p) for p in traced["polygon_holes"][i]["points"]] for i in polygon_indices]
    for h in circles:
        if h['d']<=0 or not all(math.isfinite(h[k]) for k in ('x','y','d')):
            raise PhotoPartsError("圆孔坐标或直径无效。")
    for d in dimensions:
        d.setdefault('unit','mm')
    return {"route":"B", "outline":[convert(p) for p in traced["outline"]], "circles":circles,
            "polygon_holes":polygons, "dimensions":dimensions, "expected_size":[width,height],
            "raster_ratio":traced["raster_ratio"], "thresholds":{**traced["thresholds"],**THRESHOLDS},
            "scale":{"mm_per_pixel":scale,"source":by_name["width"]["source"],"uniform":True},
            "classification":{"confirmed":True,"circle_indices":list(circle_indices),"polygon_indices":list(polygon_indices),
                              "excluded_internal_regions":len(traced["holes"])+len(traced["polygon_holes"])-len(circles)-len(polygons)}}


def compile_template(view, dimensions, *, material, qty, holes, raster_ratio):
    """Use existing render templates, requiring explicit geometry and metadata."""
    names={"plate":"plate","flange":"flange","bracket_l":"bracket"}
    part=names.get(view["shape_guess"])
    if not part:
        raise PhotoPartsError("该形状不匹配现有模板，转代码轮廓路线B。")
    if not material.strip() or not isinstance(qty,int) or isinstance(qty,bool) or qty<1:
        raise PhotoPartsError("请确认材料和数量，不能采用默认值。")
    if any(d.get("confirmed") is not True or not d.get("source") for d in dimensions):
        raise PhotoPartsError("模板参数必须逐项确认来源。")
    values={d["parameter"]:d["value"] for d in dimensions}
    if len(values)!=len(dimensions) or any(isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) or v<=0 for v in values.values()):
        raise PhotoPartsError("模板尺寸重复或不是有限正数，请先解决冲突。")
    required={"plate":{"length","width","thickness"},"bracket":{"length","width","thickness","leg"},
              "flange":{"od","id","thickness"}}[part]
    if required-set(values):
        raise PhotoPartsError("模板缺少："+"、".join(sorted(required-set(values)))+"，请补充对应标注或手动填写。")
    spec=dict(part=part,name="照片确认零件",material=material,qty=qty,**values)
    if part=="flange":
        # Explicit arbitrary-hole coordinates use contour route; template flange has its own PCD contract.
        if holes: raise PhotoPartsError("法兰螺栓孔需另行明确hole_n、hole_d、pcd，不从照片猜孔位。")
        spec.setdefault("hole_n",0);spec.setdefault("hole_d",0)
    else: spec["holes"]=holes
    manifest=Manifest.from_dict(spec)
    circles=[dict(x=h['x'],y=h['y'],d=h['d']) for h in holes]
    if part=='flange':
        circles=[{'x':0.,'y':0.,'d':values['id']}]
        for i in range(spec.get('hole_n',0)):
            angle=2*math.pi*i/spec['hole_n']+math.pi/2
            circles.append({'x':spec['pcd']/2*math.cos(angle),'y':spec['pcd']/2*math.sin(angle),'d':spec['hole_d']})
    if not math.isfinite(raster_ratio) or raster_ratio<=0:
        raise PhotoPartsError("图像包围框比例无效。")
    return {"route":"A","manifest":manifest.dump(),"dimensions":deepcopy(dimensions),
            "expected_size":[values['od'],values['od']] if part=='flange' else [values["length"],values["width"]],"circles":circles,
            "polygon_holes":[],"raster_ratio":raster_ratio,"thresholds":dict(THRESHOLDS),
            "scale":{"source":"人工确认标注→参数化模板","uniform":True}}


def readback(path, facts):
    """Read the saved file afresh; writer-side entities are never inspected."""
    doc=ezdxf.readfile(path);msp=doc.modelspace()
    contours=[e for e in msp.query('LWPOLYLINE') if e.dxf.layer=='OUTLINE']
    vertices=list(contours[0].get_points('xy')) if len(contours)==1 else []
    from ezdxf.path import make_path
    points=[(p.x,p.y) for p in make_path(contours[0]).flattening(.0001)] if contours else []
    measured=[max(p[0] for p in points)-min(p[0] for p in points),max(p[1] for p in points)-min(p[1] for p in points)] if points else [0.,0.]
    circles=list(msp.query('CIRCLE[layer=="HOLE"]'))
    offset=((min(p[0] for p in points)+max(p[0] for p in points))/2,
            (min(p[1] for p in points)+max(p[1] for p in points))/2) if points and facts['route']=='A' else (0,0)
    remaining=list(circles);holes_ok=len(circles)==len(facts['circles'])
    for expected in facts['circles']:
        match=next((c for c in remaining if abs(2*c.dxf.radius-expected['d'])<=THRESHOLDS['diameter_mm']
                    and math.dist((c.dxf.center.x-offset[0],c.dxf.center.y-offset[1]),(expected['x'],expected['y']))<=.01),None)
        if match is None: holes_ok=False
        else: remaining.remove(match)
    expected=facts['expected_size'];errors=[abs(a-b)/b for a,b in zip(measured,expected)]
    ratio=measured[0]/measured[1] if measured[1] else 0
    ratio_error=abs(ratio/facts['raster_ratio']-1)
    polygon_read=list(msp.query('LWPOLYLINE[layer=="HOLE"]'))
    polygon_ok=len(polygon_read)==len(facts.get('polygon_holes',[]))
    for actual,expected_polygon in zip(polygon_read,facts.get('polygon_holes',[])):
        actual_points=list(actual.get_points('xy'))
        polygon_ok = polygon_ok and actual.closed and len(actual_points)==len(expected_polygon) and all(
            math.dist(a,b)<=.01 for a,b in zip(actual_points,expected_polygon)) and outline.area(actual_points)>0
    checks=[{"name":"闭合外轮廓与正面积","ok":bool(len(contours)==1 and contours[0].closed and len(vertices)>=3 and outline.area(points)>0),
             "actual":{"vertices":len(vertices),"area_mm2":outline.area(points) if points else 0}},
            {"name":"孔数量与直径","ok":holes_ok and polygon_ok,"actual":{"circles":len(circles),"diameters_mm":[2*c.dxf.radius for c in circles],"polygon_holes":len(polygon_read)}},
            {"name":"标注总宽总高误差≤1%","ok":all(e<=.01+1e-12 for e in errors),"actual":{"measured_mm":measured,"expected_mm":expected,"relative_errors":errors}},
            {"name":"图像几何包围框宽高比误差≤3%","ok":ratio_error<=.03+1e-12,"actual":{"dxf_ratio":ratio,"raster_ratio":facts['raster_ratio'],"relative_error":ratio_error}}]
    for check in checks:
        check['ok']=bool(check['ok'])
    return {"checks":checks,"passed":all(c['ok'] for c in checks),"measured_mm":measured,"thresholds":dict(THRESHOLDS)}


def generate(facts):
    with tempfile.TemporaryDirectory(prefix='df_photo_parts_') as directory:
        path=Path(directory)/'photo.dxf'
        if facts['route']=='A':
            build(Manifest.from_dict(facts['manifest']),path)
            if facts['manifest']['part']=='flange':
                doc=ezdxf.readfile(path);msp=doc.modelspace()
                for circle in list(msp.query('CIRCLE[layer=="OUTLINE"]')):
                    if abs(2*circle.dxf.radius-facts['manifest']['od'])<1e-8:
                        r=circle.dxf.radius;b=math.tan(math.pi/8);cx,cy=circle.dxf.center.x,circle.dxf.center.y
                        msp.add_lwpolyline([(cx+r,cy,b),(cx,cy+r,b),(cx-r,cy,b),(cx,cy-r,b)],format='xyb',close=True,dxfattribs={'layer':'OUTLINE'})
                        msp.delete_entity(circle)
                    else:circle.dxf.layer='HOLE'
                doc.saveas(path)
        else:
            doc=ezdxf.new('R2018');doc.header['$INSUNITS']=4
            doc.layers.add('OUTLINE');doc.layers.add('HOLE',color=1)
            msp=doc.modelspace();msp.add_lwpolyline(facts['outline'],close=True,dxfattribs={'layer':'OUTLINE'})
            for h in facts['circles']: msp.add_circle((h['x'],h['y']),h['d']/2,dxfattribs={'layer':'HOLE'})
            for p in facts['polygon_holes']: msp.add_lwpolyline(p,close=True,dxfattribs={'layer':'HOLE'})
            doc.saveas(path)
        report=readback(path,facts)
        dxf=path.read_bytes()
        png=Path(preview(path,Path(directory)/'preview.png')).read_bytes()
    return {**report,"dxf":dxf,"png":png,"facts":deepcopy(facts),"sha256":hashlib.sha256(dxf).hexdigest(),
            "status":"本次四项检查全部通过" if report['passed'] else "检查未通过：请确认尺寸角色、手动填写或重拍",
            "failure_reasons":[c for c in report['checks'] if not c['ok']],
            "scope":"只验证所选视图的已确认二维轮廓与孔；不证明完整照片、隐藏结构或三维零件一致。"}
