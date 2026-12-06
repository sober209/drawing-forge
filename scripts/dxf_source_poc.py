"""One-shot experiment: ask a model for raw DXF, then independently read it."""
from __future__ import annotations

import io
import json
import math
import os
import sys
import time
import urllib.error
import urllib.request
from collections import Counter

import ezdxf
from ezdxf import bbox


PROMPT = """Return only a complete ASCII DXF file, no Markdown or explanation.
Use DXF R2010 or newer, millimeters, modelspace only. Draw a 100 x 60 mm
rectangular mounting plate centered at (0, 0). Use exactly four LINE entities
on layer OUTLINE for the rectangle corners (-50,-30), (50,-30), (50,30),
(-50,30). Draw exactly four CIRCLE entities on layer HOLE, radius 4, at
(-40,-20), (40,-20), (-40,20), (40,20). Add two native DIMENSION entities on
layer DIM that measure the 100 mm width and 60 mm height (not TEXT substitutes).
Add a simple title block using LINE entities on layer TITLE and TEXT entities
on layer TITLE containing 'MOUNTING PLATE', 'Q235B', and 'THK 6 mm'.
Output a complete file with HEADER, TABLES, BLOCKS, ENTITIES and EOF.
Do not add other modelspace entities. All coordinates and dimensions must be
exact, and dimensions must be measurable by ezdxf DIMENSION.get_measurement()."""


def near(a: float, b: float) -> bool:
    return math.isclose(a, b, abs_tol=1e-3)


def check(raw: str) -> dict:
    doc = ezdxf.read(io.StringIO(raw))
    audit = doc.audit()
    entities = list(doc.modelspace())
    counts = Counter((e.dxf.layer, e.dxftype()) for e in entities)
    outline = [e for e in entities if e.dxf.layer == "OUTLINE"]
    holes = [e for e in entities if e.dxf.layer == "HOLE"]
    dims = [e for e in entities if e.dxf.layer == "DIM"]
    title = [e for e in entities if e.dxf.layer == "TITLE"]
    expected_edges = {
        frozenset(((-50.0, -30.0), (50.0, -30.0))),
        frozenset(((50.0, -30.0), (50.0, 30.0))),
        frozenset(((50.0, 30.0), (-50.0, 30.0))),
        frozenset(((-50.0, 30.0), (-50.0, -30.0))),
    }
    actual_edges = {
        frozenset(((e.dxf.start.x, e.dxf.start.y),
                   (e.dxf.end.x, e.dxf.end.y)))
        for e in outline if e.dxftype() == "LINE"
    }
    actual_holes = sorted((round(e.dxf.center.x, 3),
                           round(e.dxf.center.y, 3), round(e.dxf.radius, 3))
                          for e in holes if e.dxftype() == "CIRCLE")
    expected_holes = sorted((x, y, 4) for x in (-40, 40) for y in (-20, 20))
    values = sorted(round(e.get_measurement(), 3)
                    for e in dims if e.dxftype() == "DIMENSION")
    title_text = " ".join(e.dxf.text for e in title if e.dxftype() == "TEXT")
    ext = bbox.extents(outline + holes)
    bounds = ([round(ext.extmin.x, 3), round(ext.extmin.y, 3),
               round(ext.extmax.x, 3), round(ext.extmax.y, 3)]
              if ext.has_data else None)
    checks = {
        "ezdxf_audit": not audit.has_errors,
        "entity_counts": counts[("OUTLINE", "LINE")] == 4
        and counts[("HOLE", "CIRCLE")] == 4
        and counts[("DIM", "DIMENSION")] == 2
        and counts[("TITLE", "TEXT")] >= 3
        and counts[("TITLE", "LINE")] >= 1,
        "layer_names": {"OUTLINE", "HOLE", "DIM", "TITLE"}.issubset(
            layer.dxf.name for layer in doc.layers),
        "outline_coordinates": actual_edges == expected_edges,
        "hole_coordinates": actual_holes == expected_holes,
        "dimension_values": len(values) == 2 and near(values[0], 60) and near(values[1], 100),
        "overall_bbox": bounds == [-50, -30, 50, 30],
        "title_text": all(word in title_text for word in ("MOUNTING PLATE", "Q235B", "THK 6 mm")),
    }
    return {"passed": all(checks.values()), "checks": checks,
            "counts": {f"{layer}/{kind}": count for (layer, kind), count in sorted(counts.items())},
            "dimension_values": values, "bounds": bounds,
            "audit_errors": len(audit.errors)}


def self_test() -> None:
    doc = ezdxf.new("R2010", setup=True)
    for layer in ("OUTLINE", "HOLE", "DIM", "TITLE"):
        doc.layers.new(layer)
    msp = doc.modelspace()
    corners = [(-50, -30), (50, -30), (50, 30), (-50, 30)]
    for start, end in zip(corners, corners[1:] + corners[:1]):
        msp.add_line(start, end, dxfattribs={"layer": "OUTLINE"})
    for x in (-40, 40):
        for y in (-20, 20):
            msp.add_circle((x, y), 4, dxfattribs={"layer": "HOLE"})
    msp.add_linear_dim(base=(0, -40), p1=(-50, -30), p2=(50, -30),
                       angle=0, dxfattribs={"layer": "DIM"}).render()
    msp.add_linear_dim(base=(60, 0), p1=(50, -30), p2=(50, 30),
                       angle=90, dxfattribs={"layer": "DIM"}).render()
    msp.add_line((70, -30), (100, -30), dxfattribs={"layer": "TITLE"})
    for i, label in enumerate(("MOUNTING PLATE", "Q235B", "THK 6 mm")):
        msp.add_text(label, dxfattribs={"layer": "TITLE", "insert": (70, -20 + i * 8)})
    stream = io.StringIO()
    doc.write(stream)
    result = check(stream.getvalue())
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if not result["passed"]:
        raise SystemExit(1)


def main() -> None:
    if "--self-test" in sys.argv:
        self_test()
        return
    key = os.environ.get("OPENAI_API_KEY", "")
    base = os.environ.get("OPENAI_BASE_URL", "").rstrip("/")
    model = os.environ.get("OPENAI_MODEL", "")
    if not (key and base and model):
        raise SystemExit("Model endpoint is not configured")
    body = json.dumps({"model": model,
                       "messages": [{"role": "user", "content": PROMPT}],
                       "max_completion_tokens": 16000}).encode("utf-8")
    request = urllib.request.Request(
        base + "/chat/completions", data=body,
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"})
    start = time.monotonic()
    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            payload = json.load(response)
        if "choices" not in payload:
            error = payload.get("error", {})
            if isinstance(error, dict):
                detail = str(error.get("message", ""))[:200]
                code = str(error.get("code", ""))[:80]
            else:
                detail, code = "", ""
            raise ValueError(f"HTTP 200 without choices; code={code}; detail={detail}")
        raw = payload["choices"][0]["message"]["content"] or ""
        if not isinstance(raw, str):
            raise ValueError("Model returned non-text content")
        result = check(raw)
        result["model"] = model
        result["elapsed_seconds"] = round(time.monotonic() - start, 2)
        result["response_characters"] = len(raw)
        result["usage"] = payload.get("usage", {})
    except (urllib.error.URLError, ValueError, KeyError, TypeError, ezdxf.DXFError) as exc:
        result = {"passed": False, "model": model,
                  "elapsed_seconds": round(time.monotonic() - start, 2),
                  "failure": type(exc).__name__ + ": " + str(exc)[:300]}
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
