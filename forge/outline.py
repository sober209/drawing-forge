"""Deterministic raster tracing. No model-generated contour coordinates.

Closed white faces are filled before opening away thin annotation strokes.
Internal faces remain candidates: an image alone cannot distinguish a hole from
a feature/hidden-line face. Their classification must be confirmed separately.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import io
import math
import random

import numpy as np
from PIL import Image, ImageFilter, ImageOps


class OutlineError(ValueError):
    pass


@dataclass(frozen=True)
class TraceConfig:
    window: int = 31
    offset: float = 9.0
    close_size: int = 3
    cleanup_size: int = 5
    max_vertices: int = 40
    circle_min: float = .85


def grayscale(data: bytes):
    try:
        with Image.open(io.BytesIO(data)) as source:
            if source.width * source.height > 16_000_000:
                raise OutlineError("图像超过1600万像素，请缩小后重拍或手动填写。")
            image = ImageOps.exif_transpose(source).convert("L")
            image.thumbnail((1600, 1600))
            return np.asarray(image).copy()
    except (OSError, ValueError) as error:
        if isinstance(error, OutlineError):
            raise
        raise OutlineError("照片无法读取，请重拍或手动填写。") from None


def adaptive_threshold(gray, window=31, offset=9.0):
    if window < 3 or window % 2 == 0 or not 0 < offset < 128:
        raise OutlineError("自适应阈值参数无效。")
    radius = window // 2
    padded = np.pad(gray.astype(np.float64), radius, mode="reflect")
    integral = np.pad(padded, ((1, 0), (1, 0))).cumsum(0).cumsum(1)
    means = (integral[window:, window:] - integral[:-window, window:]
             - integral[window:, :-window] + integral[:-window, :-window]) / (window*window)
    return gray < means-offset


def morphology(mask, size, close=True):
    if size <= 1:
        return mask.copy()
    image = Image.fromarray((mask*255).astype("uint8"))
    first, second = (ImageFilter.MaxFilter(size), ImageFilter.MinFilter(size)) if close else (ImageFilter.MinFilter(size), ImageFilter.MaxFilter(size))
    return np.asarray(image.filter(first).filter(second)) > 0


def components(mask, eight=True):
    """Run-length union labeling, bounded by the 1600px image input limit."""
    height, width = mask.shape
    runs, parents, previous = [], [], []
    def root(i):
        while parents[i] != i:
            parents[i] = parents[parents[i]]
            i = parents[i]
        return i
    for y in range(height):
        changes = np.diff(np.pad(mask[y].astype(np.int8), (1, 1)))
        starts, ends = np.flatnonzero(changes == 1), np.flatnonzero(changes == -1)
        current, cursor = [], 0
        for start, end in zip(starts, ends):
            i = len(runs)
            runs.append((y, int(start), int(end)))
            parents.append(i)
            pad = 1 if eight else 0
            while cursor < len(previous) and runs[previous[cursor]][2] <= start-pad:
                cursor += 1
            for other in previous[cursor:]:
                _, left, right = runs[other]
                if left >= end+pad:
                    break
                a, b = root(i), root(other)
                parents[a] = b
            current.append(i)
        previous = current
    groups = defaultdict(list)
    for i, run in enumerate(runs):
        groups[root(i)].append(run)
    result = []
    for group in groups.values():
        area = sum(end-start for _, start, end in group)
        border = any(y in (0, height-1) or start == 0 or end == width for y, start, end in group)
        result.append({"runs": group, "area": area, "border": border})
    return sorted(result, key=lambda c: c["area"], reverse=True)


def component_mask(component, shape):
    mask = np.zeros(shape, dtype=bool)
    for y, start, end in component["runs"]:
        mask[y, start:end] = True
    return mask


def area(points):
    return abs(sum(a[0]*b[1]-b[0]*a[1] for a, b in zip(points, points[1:]+points[:1]))) / 2


def boundary(mask):
    """Trace oriented pixel-edge loops; choose the largest exterior loop."""
    padded = np.pad(mask, 1)
    center = padded[1:-1, 1:-1]
    edges = defaultdict(list)
    for side, neighbor in enumerate((padded[:-2, 1:-1], padded[1:-1, 2:], padded[2:, 1:-1], padded[1:-1, :-2])):
        ys, xs = np.nonzero(center & ~neighbor)
        for x, y in zip(xs.tolist(), ys.tolist()):
            a, b = (((x, y), (x+1, y)), ((x+1, y), (x+1, y+1)),
                    ((x+1, y+1), (x, y+1)), ((x, y+1), (x, y)))[side]
            edges[a].append(b)
    loops = []
    while edges:
        start = next(iter(edges))
        current, points = start, []
        for _ in range(mask.size*4):
            points.append(current)
            choices = edges.get(current)
            if not choices:
                break
            nxt = choices.pop()
            if not choices:
                del edges[current]
            current = nxt
            if current == start:
                if len(points) >= 3:
                    loops.append(points)
                break
    if not loops:
        raise OutlineError("轮廓未闭合：未找到有效像素边界，请重拍或手动填写。")
    return max(loops, key=area)


def _rdp(points, epsilon):
    if len(points) < 3:
        return points
    a, b = np.asarray(points[0]), np.asarray(points[-1])
    vector = b-a
    coords = np.asarray(points)
    norm = np.linalg.norm(vector)
    distances = np.linalg.norm(coords-a, axis=1) if not norm else np.abs(vector[0]*(coords[:, 1]-a[1])-vector[1]*(coords[:, 0]-a[0]))/norm
    index = int(np.argmax(distances))
    if distances[index] <= epsilon:
        return [points[0], points[-1]]
    return _rdp(points[:index+1], epsilon)[:-1] + _rdp(points[index:], epsilon)


def simplify(points, maximum=40):
    start = min(range(len(points)), key=lambda i: points[i])
    ring = points[start:]+points[:start]
    split = max(range(len(ring)), key=lambda i: math.dist(ring[0], ring[i]))
    diagonal = math.hypot(np.ptp(np.asarray(points)[:, 0]), np.ptp(np.asarray(points)[:, 1]))
    epsilon = max(.5, diagonal*.001)
    for _ in range(24):
        simplified = _rdp(ring[:split+1], epsilon)[:-1] + _rdp(ring[split:]+[ring[0]], epsilon)[:-1]
        if len(simplified) <= maximum:
            break
        epsilon *= 1.25
    if len(simplified) < 3 or area(simplified) <= 0:
        raise OutlineError("轮廓简化后无效，请重拍。")
    # Six vertices minimum does not mean six corners: insert collinear midpoints.
    while len(simplified) < 6:
        i = max(range(len(simplified)), key=lambda j: math.dist(simplified[j], simplified[(j+1) % len(simplified)]))
        a, b = simplified[i], simplified[(i+1) % len(simplified)]
        simplified.insert(i+1, ((a[0]+b[0])/2, (a[1]+b[1])/2))
    return [[float(x), float(y)] for x, y in simplified], epsilon


def minimum_circle(points):
    """Deterministic randomized incremental smallest enclosing circle."""
    points = list(dict.fromkeys(tuple(p) for p in points))
    random.Random(0).shuffle(points)
    circle = None
    def contains(c, p):
        return c is not None and math.dist(c[:2], p) <= c[2]+1e-7
    def diameter(a, b):
        return ((a[0]+b[0])/2, (a[1]+b[1])/2, math.dist(a, b)/2)
    def circum(a, b, c):
        bx, by, cx, cy = b[0]-a[0], b[1]-a[1], c[0]-a[0], c[1]-a[1]
        d = 2*(bx*cy-by*cx)
        if abs(d) < 1e-9:
            candidates = [diameter(a, b), diameter(a, c), diameter(b, c)]
            return min((v for v in candidates if all(contains(v, p) for p in (a,b,c))), key=lambda v: v[2])
        ux = (cy*(bx*bx+by*by)-by*(cx*cx+cy*cy))/d
        uy = (bx*(cx*cx+cy*cy)-cx*(bx*bx+by*by))/d
        return (a[0]+ux, a[1]+uy, math.hypot(ux, uy))
    for i, p in enumerate(points):
        if contains(circle, p):
            continue
        circle = (*p, 0.)
        for j, q in enumerate(points[:i]):
            if contains(circle, q):
                continue
            circle = diameter(p, q)
            for r in points[:j]:
                if not contains(circle, r):
                    circle = circum(p, q, r)
    return circle


def circle_candidates(gray, body):
    """Gradient-directed circle voting; centerlines do not split a circle here.

    Evidence is the fraction of circumference supported by nearby dark pixels,
    plus radial gradient coverage. No model coordinates or known diameters enter.
    """
    smooth=np.asarray(Image.fromarray(gray).filter(ImageFilter.GaussianBlur(.7)),dtype=float)
    gy,gx=np.gradient(smooth);magnitude=np.hypot(gx,gy)
    threshold=max(12.,float(np.percentile(magnitude[magnitude>0],65))) if np.any(magnitude) else 12.
    ys,xs=np.nonzero(magnitude>threshold)
    if len(xs)>40000:
        step=math.ceil(len(xs)/40000);xs,ys=xs[::step],ys[::step]
    norm=magnitude[ys,xs];nx,ny=gx[ys,xs]/norm,gy[ys,xs]/norm
    height,width=gray.shape
    dark=adaptive_threshold(gray)
    supported=np.asarray(Image.fromarray((dark*255).astype('uint8')).filter(ImageFilter.MaxFilter(5)))>0
    angles=np.linspace(0,2*math.pi,144,endpoint=False)
    proposals=[]
    for radius in range(6,max(7,min(height,width)//3),2):
        votes=np.zeros(gray.shape,dtype=np.int32)
        for sign in (-1,1):
            cx=np.rint(xs+sign*radius*nx).astype(int);cy=np.rint(ys+sign*radius*ny).astype(int)
            valid=(cx>=0)&(cx<width)&(cy>=0)&(cy<height)
            np.add.at(votes,(cy[valid],cx[valid]),1)
        # Blur the center votes without requiring exact subpixel concentricity.
        pooled=votes.copy()
        for dy in (-1,0,1):
            for dx in (-1,0,1):
                if dx or dy: pooled+=np.roll(np.roll(votes,dy,axis=0),dx,axis=1)
        for _ in range(3):
            y,x=np.unravel_index(np.argmax(pooled),pooled.shape)
            score=pooled[y,x]
            if score < max(45, 3.2*radius):
                break
            pooled[max(0,y-5):y+6,max(0,x-5):x+6]=0
            if not body[y,x]:continue
            px=np.rint(x+radius*np.cos(angles)).astype(int);py=np.rint(y+radius*np.sin(angles)).astype(int)
            if np.any((px<2)|(px>=width-2)|(py<2)|(py>=height-2)):continue
            coverage=float(np.mean(supported[py,px]))
            radial=[]
            for xx,yy,a in zip(px,py,angles):
                alignment=np.abs(gx[yy-2:yy+3,xx-2:xx+3]*math.cos(a)+gy[yy-2:yy+3,xx-2:xx+3]*math.sin(a))
                radial.append(float(alignment.max())>threshold)
            radial_coverage=float(np.mean(radial))
            if coverage>.9 and radial_coverage>.85:
                proposals.append({'x':float(x),'y':float(y),'r':float(radius),'coverage':coverage,
                                  'radial_coverage':radial_coverage,'votes':int(score)})
    kept=[]
    for candidate in sorted(proposals,key=lambda h:(h['radial_coverage'],h['coverage'],h['votes']),reverse=True):
        if any(math.dist((h['x'],h['y']),(candidate['x'],candidate['y']))<max(5,candidate['r']*.15)
               and abs(h['r']-candidate['r'])<max(5,candidate['r']*.15) for h in kept):continue
        # Fit pixels with radial gradients near the voted circle; minimum enclosing
        # circle then gives a conservative measured radius for this raster ring.
        cx,cy,r=candidate['x'],candidate['y'],candidate['r']
        distances=np.hypot(xs-cx,ys-cy)
        alignment=np.abs(nx*(xs-cx)+ny*(ys-cy))/np.maximum(distances,1e-6)
        keep=(np.abs(distances-r)<2.5)&(alignment>.85)
        if np.count_nonzero(keep)>=20:
            xx,yy=xs[keep].astype(float),ys[keep].astype(float)
            matrix=np.column_stack((2*xx,2*yy,np.ones(len(xx))))
            solution=np.linalg.lstsq(matrix,xx*xx+yy*yy,rcond=None)[0]
            cx,cy=solution[:2];r=math.sqrt(max(0,solution[2]+cx*cx+cy*cy))
            candidate.update(x=float(cx),y=float(cy),r=float(r))
        candidate['circularity']=candidate['radial_coverage']
        candidate['method']='gradient_circle_with_circumference_evidence'
        kept.append(candidate)
    return kept


def trace(data: bytes, config: TraceConfig | None = None):
    config = config or TraceConfig()
    gray = grayscale(data)
    ink = adaptive_threshold(gray, config.window, config.offset)
    ink = morphology(ink, config.close_size)
    # A clear margin lets flood-fill identify the true exterior.
    ink = np.pad(ink, 4)
    faces = [c for c in components(~ink, eight=False) if not c["border"] and c["area"] >= 9]
    filled = ink.copy()
    for face in faces:
        for y, start, end in face["runs"]:
            filled[y, start:end] = True
    body = morphology(filled, config.cleanup_size, close=False)
    bodies = components(body)
    if not bodies or bodies[0]["area"] < gray.size*.015:
        raise OutlineError("未找到足够大的闭合轮廓（面积不足1.5%）；可能有断线或裁剪切边，请重拍或手动填写。")
    body = component_mask(bodies[0], body.shape)
    raw_boundary = boundary(body)
    vertices, epsilon = simplify(raw_boundary, config.max_vertices)
    vertices = [[x-4, y-4] for x, y in vertices]
    # Independent raster extent before simplification; never derive the ratio
    # reference from the simplified geometry that will be written to DXF.
    raw_xs,raw_ys=zip(*raw_boundary)
    bbox=[float(min(raw_xs)-4),float(min(raw_ys)-4),float(max(raw_xs)-4),float(max(raw_ys)-4)]
    holes, polygons = [], []
    for face in faces:
        if face["area"] < max(16, bodies[0]["area"]*.0003):
            continue
        mask = component_mask(face, body.shape)
        if np.count_nonzero(mask & body) < face["area"]*.95:
            continue
        loop = boundary(mask)
        cx, cy, radius = minimum_circle(loop)
        circularity = face["area"] / (math.pi*radius*radius) if radius else 0
        if circularity > config.circle_min:
            holes.append({"x": cx-4, "y": cy-4, "r": radius, "circularity": circularity})
        else:
            poly, _ = simplify(loop, config.max_vertices)
            polygons.append({"points": [[x-4, y-4] for x, y in poly], "area_px": face["area"], "circularity": circularity})
    ring_candidates=circle_candidates(gray,body[4:-4,4:-4])
    for ring in ring_candidates:
        if not any(math.dist((h['x'],h['y']),(ring['x'],ring['y']))<5 and abs(h['r']-ring['r'])<5 for h in holes):
            holes.append(ring)
    return {"outline": vertices, "holes": holes, "polygon_holes": polygons, "bbox_px": bbox,
            "image_size": [gray.shape[1], gray.shape[0]], "raster_ratio": (bbox[2]-bbox[0])/(bbox[3]-bbox[1]),
            "thresholds": {"adaptive_window": config.window, "adaptive_offset": config.offset,
                           "close_size": config.close_size, "cleanup_size": config.cleanup_size,
                           "circle_min": config.circle_min, "simplify_epsilon_px": epsilon,
                           "circle_votes_min":45,"circle_votes_per_radius_min":3.2,
                           "dimension_relative": .01, "ratio_relative": .03, "diameter_mm": .01},
            "classification_required": True,
            "warning": "闭合内部区域只是孔候选，也可能是台阶、隐藏线或标注；必须人工确认，不据此判断盲孔/沉孔。"}


def overlay(data, traced):
    from PIL import ImageDraw
    image = Image.fromarray(grayscale(data)).convert("RGB")
    draw = ImageDraw.Draw(image)
    points = [tuple(p) for p in traced["outline"]]
    draw.line(points+[points[0]], fill="red", width=2)
    for index,hole in enumerate(traced["holes"],1):
        x,y,r = hole["x"],hole["y"],hole["r"]
        draw.ellipse((x-r,y-r,x+r,y+r),outline="blue",width=2)
        draw.text((x+3,y+3),f'C{index}',fill='blue')
    for index,hole in enumerate(traced["polygon_holes"],1):
        points = [tuple(p) for p in hole["points"]]
        draw.line(points+[points[0]],fill="orange",width=1)
        cx=sum(p[0] for p in points)/len(points);cy=sum(p[1] for p in points)/len(points)
        draw.text((cx,cy),f'P{index}',fill='#a65b00')
    output=io.BytesIO();image.save(output,"PNG")
    return output.getvalue()
