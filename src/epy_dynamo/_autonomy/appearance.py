"""Sheet appearance: ACI layers, lineweights, hatches and annotations.

The reference Revit sheets carry the intended appearance in their layer
table, hatch patterns and annotation entities.  This module reads that
information, keeps it in the sections index and writes it back to the
delivery DXF without touching the section geometry.
"""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

LAYER_STYLES = {
    "A-DETL-THIN": {"color": 151, "lineweight": 18},
    "A-DETL-GENF": {"color": 92, "lineweight": 18},
    "C-TOPO-PATT": {"color": 8, "lineweight": 100},
    "C-TOPO-HDLN": {"color": 1, "lineweight": 18},
    "C-TOPO-SDVS": {"color": 7, "lineweight": 18},
    "C-TOPO": {"color": 7, "lineweight": 18},
    "C-ROAD": {"color": 133, "lineweight": 18},
    "A-FLOR-LEVL": {"color": 51, "lineweight": 9},
    "G-ANNO-DIMS": {"color": 111, "lineweight": 9},
    "G-ANNO-TEXT": {"color": 231, "lineweight": 9},
    "G-ANNO-TTLB": {"color": 6, "lineweight": 9},
    "G-ANNO-NPLT": {"color": 191, "lineweight": -3, "plot": 0},
    "Defpoints": {"color": 7, "lineweight": -3, "plot": 0},
}

ANNOTATION_LAYERS = (
    "G-ANNO-DIMS",
    "G-ANNO-TEXT",
    "A-FLOR-LEVL",
    "G-ANNO-TTLB",
)
NON_PLOT_LAYERS = ("G-ANNO-NPLT", "Defpoints")
GEOMETRY_PREFIXES = ("G-ANNO", "C-TOPO")


def layer_style(layer) -> dict:
    """Return the style of one ezdxf layer as a plain dictionary."""
    return {
        "color": int(layer.dxf.get("color", 7)),
        "lineweight": int(layer.dxf.get("lineweight", -3)),
        "plot": int(layer.dxf.get("plot", 1)),
        "linetype": str(layer.dxf.get("linetype", "Continuous")),
    }


def read_layer_table(reference_dir: Path) -> dict[str, dict]:
    """Read the layer table of every reference sheet (first value wins)."""
    import ezdxf

    table: dict[str, dict] = {}
    for dxf_path in sorted(Path(reference_dir).rglob("C-30*.dxf")):
        try:
            doc = ezdxf.readfile(str(dxf_path))
        except Exception:
            continue
        for layer in doc.layers:
            name = str(layer.dxf.name)
            if name not in table:
                table[name] = layer_style(layer)
    return table


def finalize_layer_table(table: dict[str, dict]) -> dict[str, dict]:
    """Merge the reference layer table with the required default styles."""
    result = {name: dict(style) for name, style in LAYER_STYLES.items()}
    result.update(table or {})
    return result


def ensure_layers(doc, table: dict[str, dict]) -> dict[str, dict]:
    """Create/update every layer with its ACI color and lineweight."""
    styles = finalize_layer_table(table)
    for name in sorted(styles):
        style = styles[name]
        error = None
        try:
            layer = doc.layers.get(name)
        except Exception as exc:  # noqa: BLE001 - missing entries are normal
            error = exc
            layer = None
        if layer is None:
            layer = doc.layers.add(name, color=int(style.get("color", 7)),
                                   lineweight=int(style.get("lineweight", -3)))
            _ = error
        layer.dxf.color = int(style.get("color", 7))
        layer.dxf.lineweight = int(style.get("lineweight", -3))
        layer.dxf.plot = int(style.get("plot", 1))
    return styles


def translate_pattern_definition(lines, y_offset: float) -> list:
    """Move a hatch pattern definition to the section row position."""
    result = []
    for line in lines or []:
        try:
            base = list(line[1])
            translated = [
                float(line[0]),
                [float(base[0]), float(base[1]) + y_offset],
                [float(line[2][0]), float(line[2][1])],
                [float(value) for value in line[3]],
            ]
        except Exception:
            continue
        result.append(translated)
    return result


def _color(value) -> int:
    try:
        color = int(value)
    except Exception:
        color = 256
    return 256 if color == 0 else color


def _lineweight(value) -> int:
    try:
        weight = int(value)
    except Exception:
        weight = -1
    return -1 if weight == -2 else weight


def _rect_distance(px: float, py: float, frame) -> float:
    xmin, xmax, ymin, ymax = [float(value) for value in frame]
    dx = max(xmin - px, 0.0, px - xmax)
    dy = max(ymin - py, 0.0, py - ymax)
    return math.hypot(dx, dy)


def _entity_point(entity):
    """Return a point used to assign an annotation to its section."""
    try:
        if entity.dxftype() == "LINE":
            start = entity.dxf.start
            end = entity.dxf.end
            return ((float(start.x) + float(end.x)) / 2.0,
                    (float(start.y) + float(end.y)) / 2.0)
        if entity.dxftype() == "HATCH":
            xs: list[float] = []
            ys: list[float] = []
            for path in entity.paths:
                for edge in getattr(path, "edges", []):
                    for key in ("start", "end"):
                        point = getattr(edge, key, None)
                        if point is not None:
                            xs.append(float(point[0]))
                            ys.append(float(point[1]))
            if xs and ys:
                return (sum(xs) / len(xs), sum(ys) / len(ys))
            return None
        insert = entity.dxf.insert
        return (float(insert.x), float(insert.y))
    except Exception:
        return None


def _mtext_text(entity) -> str:
    try:
        return str(entity.text)
    except Exception:
        return ""


def _hatch_loops(entity, xc: float, zc: float) -> list[list[list[float]]]:
    loops: list[list[list[float]]] = []
    try:
        from ezdxf.entities.boundary_paths import ArcEdge, LineEdge

        for path in entity.paths:
            points: list[list[float]] = []
            if hasattr(path, "vertices"):
                for vertex in path.vertices:
                    points.append([round((float(vertex[0]) - xc) / 1000.0, 5),
                                   round((float(vertex[1]) - zc) / 1000.0, 5)])
            else:
                for edge in path.edges:
                    if isinstance(edge, LineEdge):
                        for point in (edge.start, edge.end):
                            points.append([
                                round((float(point[0]) - xc) / 1000.0, 5),
                                round((float(point[1]) - zc) / 1000.0, 5)])
                    elif isinstance(edge, ArcEdge):
                        arc = _arc_points(edge)
                        for point in arc:
                            points.append([
                                round((float(point[0]) - xc) / 1000.0, 5),
                                round((float(point[1]) - zc) / 1000.0, 5)])
            if len(points) >= 3:
                loops.append(points)
    except Exception:
        return []
    return loops


def _arc_points(edge, count: int = 12):
    center = (float(edge.center[0]), float(edge.center[1]))
    radius = float(edge.radius)
    start = math.radians(float(edge.start_angle))
    end = math.radians(float(edge.end_angle))
    if not edge.ccw:
        start, end = end, start
    if end < start:
        end += 2.0 * math.pi
    return [(center[0] + radius * math.cos(start
                                            + (end - start) * k / count),
             center[1] + radius * math.sin(start
                                            + (end - start) * k / count))
            for k in range(count + 1)]


def annotation_record(entity, xc: float, zc: float) -> dict | None:
    """Convert a reference annotation entity to section-relative meters."""
    kind = entity.dxftype()
    layer = str(entity.dxf.layer)
    color = _color(entity.dxf.get("color", 256))
    lineweight = _lineweight(entity.dxf.get("lineweight", -1))
    if kind == "LINE":
        start = entity.dxf.start
        end = entity.dxf.end
        return {
            "kind": "line",
            "layer": layer,
            "color": _color(entity.dxf.get("color", 256)),
            "lineweight": lineweight,
            "points": [
                round((float(start.x) - xc) / 1000.0, 4),
                round((float(start.y) - zc) / 1000.0, 4),
                round((float(end.x) - xc) / 1000.0, 4),
                round((float(end.y) - zc) / 1000.0, 4),
            ],
        }
    if kind == "TEXT":
        insert = entity.dxf.insert
        return {
            "kind": "text",
            "layer": layer,
            "color": _color(entity.dxf.get("color", 256)),
            "lineweight": lineweight,
            "position": [
                round((float(insert.x) - xc) / 1000.0, 4),
                round((float(insert.y) - zc) / 1000.0, 4),
            ],
            "text": str(entity.dxf.text),
            "height": round(float(entity.dxf.height) / 1000.0, 4),
            "rotation": round(float(entity.dxf.get("rotation", 0.0)), 4),
            "halign": int(entity.dxf.get("halign", 0)),
            "valign": int(entity.dxf.get("valign", 0)),
        }
    if kind == "MTEXT":
        insert = entity.dxf.insert
        return {
            "kind": "mtext",
            "layer": layer,
            "color": color,
            "lineweight": lineweight,
            "position": [
                round((float(insert.x) - xc) / 1000.0, 4),
                round((float(insert.y) - zc) / 1000.0, 4),
            ],
            "text": _mtext_text(entity),
            "height": round(float(entity.dxf.char_height) / 1000.0, 4),
            "rotation": round(float(entity.get_rotation()), 3),
            "attachment": int(entity.dxf.get("attachment_point", 1)),
        }
    if kind == "HATCH":
        loops = _hatch_loops(entity, xc, zc)
        if not loops:
            return None
        return {
            "kind": "hatch",
            "layer": layer,
            "color": color,
            "lineweight": lineweight,
            "solid": True,
            "loops": loops,
        }
    return None


def collect_annotations(msp, sections: list[dict],
                        max_distance: float = 20000.0) -> dict[int, list]:
    """Assign every reference annotation to its nearest section frame."""
    result: dict[int, list] = {int(item["number"]): [] for item in sections}
    for entity in msp:
        try:
            layer = str(entity.dxf.layer)
        except Exception:
            continue
        if layer not in ANNOTATION_LAYERS or layer in NON_PLOT_LAYERS:
            continue
        kind = entity.dxftype()
        if kind not in ("LINE", "TEXT", "MTEXT", "HATCH"):
            continue
        if kind == "LINE" and layer == "A-FLOR-LEVL":
            continue
        point = _entity_point(entity)
        if point is None:
            continue
        best = None
        best_distance = None
        for section in sections:
            distance = _rect_distance(point[0], point[1], section["frame"])
            if best_distance is None or distance < best_distance:
                best = section
                best_distance = distance
        if (best is None or best_distance is None
                or best_distance > max_distance):
            continue
        xc, zc = [float(value) for value in best["anchor"]]
        record = annotation_record(entity, xc, zc)
        if record is not None:
            result[int(best["number"])].append(record)
    return result


def index_geometry_fingerprint(payload: dict) -> str:
    """Hash the geometry and fill loops of an sections index."""
    rows = []
    for section in payload.get("sections", []):
        rows.append({
            "number": section.get("number"),
            "geometry": section.get("geometry") or [],
            "fills": [
                {
                    "pattern": fill.get("pattern"),
                    "solid": fill.get("solid"),
                    "color": fill.get("color"),
                    "loops": fill.get("loops") or [],
                }
                for fill in section.get("fills") or []
            ],
        })
    return _sha(rows)


def _section_top0(geometry) -> float:
    """Top elevation of a section at its axis (x=0), in section meters."""
    values = []
    for x1, z1, x2, z2 in geometry or []:
        if min(x1, x2) - 1e-9 <= 0.0 <= max(x1, x2) + 1e-9:
            if abs(x2 - x1) < 1e-9:
                values.append(max(z1, z2))
            else:
                values.append(z1 + (-x1) / (x2 - x1) * (z2 - z1))
    return float(max(values)) if values else 0.0


def index_shape_match(old: dict, new: dict, tol: float = 1e-3) -> dict:
    """Compare index shapes with the calzada datum removed.

    Pattern names, colors and solid flags are appearance metadata and are
    intentionally ignored; only linework and fill outlines must match.
    """
    old_by = {int(s["number"]): s for s in old.get("sections", [])}
    new_by = {int(s["number"]): s for s in new.get("sections", [])}
    if set(old_by) != set(new_by):
        return {"matched": False, "max_diff": None,
                "reason": "section numbers differ"}
    worst = 0.0
    for number in sorted(new_by):
        a = old_by[number]
        b = new_by[number]
        ga = a.get("geometry") or []
        gb = b.get("geometry") or []
        if len(ga) != len(gb):
            return {"matched": False, "max_diff": None,
                    "reason": f"section {number}: line count differs"}
        ta = _section_top0(ga)
        tb = _section_top0(gb)
        for ra, rb in zip(ga, gb, strict=False):
            worst = max(worst,
                        abs(float(ra[0]) - float(rb[0])),
                        abs(float(ra[2]) - float(rb[2])),
                        abs((float(ra[1]) - ta) - (float(rb[1]) - tb)),
                        abs((float(ra[3]) - ta) - (float(rb[3]) - tb)))
        fa = a.get("fills") or []
        fb = b.get("fills") or []
        if len(fa) != len(fb):
            return {"matched": False, "max_diff": None,
                    "reason": f"section {number}: fill count differs"}
        for fill_a, fill_b in zip(fa, fb, strict=False):
            la = fill_a.get("loops") or []
            lb = fill_b.get("loops") or []
            if len(la) != len(lb):
                return {"matched": False, "max_diff": None,
                        "reason": f"section {number}: loop count differs"}
            for loop_a, loop_b in zip(la, lb, strict=False):
                if len(loop_a) != len(loop_b):
                    return {"matched": False, "max_diff": None,
                            "reason": f"section {number}: loop size differs"}
                for pa, pb in zip(loop_a, loop_b, strict=False):
                    worst = max(worst,
                                abs(float(pa[0]) - float(pb[0])),
                                abs((float(pa[1]) - ta)
                                    - (float(pb[1]) - tb)))
        if worst > tol:
            return {"matched": False, "max_diff": round(worst, 6),
                    "reason": f"section {number}: shape differs"}
    return {"matched": True, "max_diff": round(worst, 6),
            "sections": len(new_by)}


def _dxf_shape(dxf_path: Path) -> dict:
    import ezdxf

    doc = ezdxf.readfile(str(dxf_path))
    segments = []
    hatches = []
    datum_segments: dict[int, list] = {}
    for entity in doc.modelspace():
        try:
            layer = str(entity.dxf.layer)
        except Exception:
            layer = ""
        if (layer.startswith("G-ANNO") or layer.startswith("C-TOPO")
                or layer == "TERRENO" or layer in NON_PLOT_LAYERS):
            continue
        if entity.dxftype() == "LINE":
            start, end = entity.dxf.start, entity.dxf.end
            row = int(round(-((float(start.y) + float(end.y)) / 2.0) / 30.0))
            segment = (row, float(start.x), float(start.y),
                       float(end.x), float(end.y))
            segments.append(segment)
            datum_segments.setdefault(row, []).append(segment[1:])
        elif entity.dxftype() == "HATCH":
            points = []
            for path in entity.paths:
                if hasattr(path, "vertices"):
                    for vertex in path.vertices:
                        points.append((float(vertex[0]), float(vertex[1])))
                else:
                    for edge in getattr(path, "edges", []):
                        for key in ("start", "end"):
                            point = getattr(edge, key, None)
                            if point is not None:
                                points.append((float(point[0]),
                                               float(point[1])))
            if not points:
                continue
            row = int(round(-sum(p[1] for p in points) / len(points) / 30.0))
            hatches.append((row, points))
            for k in range(len(points) - 1):
                x1, y1 = points[k]
                x2, y2 = points[k + 1]
                datum_segments.setdefault(row, []).append(
                    (x1, y1, x2, y2))
    datum = {}
    for row, segs in datum_segments.items():
        values = []
        for x1, y1, x2, y2 in segs:
            if min(x1, x2) - 1e-9 <= 0.0 <= max(x1, x2) + 1e-9:
                if abs(x2 - x1) < 1e-9:
                    values.append(max(y1, y2))
                else:
                    values.append(y1 + (-x1) / (x2 - x1) * (y2 - y1))
        datum[row] = max(values) if values else 0.0
    lines = []
    for row, x1, y1, x2, y2 in segments:
        z = datum.get(row, 0.0)
        lines.append((row, x1, y1 - z, x2, y2 - z))
    hatch_rows = []
    for row, points in hatches:
        z = datum.get(row, 0.0)
        hatch_rows.append((row, [(x, y - z) for x, y in points]))
    return {"lines": lines, "hatches": hatch_rows}


def geometry_shape_match(old_dxf: Path, new_dxf: Path,
                         tol: float = 1e-3) -> dict:
    """Compare delivery linework with the calzada datum removed."""
    old = _dxf_shape(old_dxf)
    new = _dxf_shape(new_dxf)
    if len(old["lines"]) != len(new["lines"]):
        return {"matched": False, "max_diff": None,
                "reason": "line count differs"}
    if len(old["hatches"]) != len(new["hatches"]):
        return {"matched": False, "max_diff": None,
                "reason": "hatch count differs"}
    worst = 0.0
    for a, b in zip(old["lines"], new["lines"], strict=False):
        if a[0] != b[0]:
            return {"matched": False, "max_diff": None,
                    "reason": "line row differs"}
        worst = max(worst, abs(a[1] - b[1]), abs(a[2] - b[2]),
                    abs(a[3] - b[3]), abs(a[4] - b[4]))
    for (row_a, points_a), (row_b, points_b) in zip(
            old["hatches"], new["hatches"], strict=False):
        if row_a != row_b or len(points_a) != len(points_b):
            return {"matched": False, "max_diff": None,
                    "reason": "hatch shape differs"}
        for pa, pb in zip(points_a, points_b, strict=False):
            worst = max(worst, abs(pa[0] - pb[0]), abs(pa[1] - pb[1]))
        if worst > tol:
            return {"matched": False, "max_diff": round(worst, 6),
                    "reason": "shape differs"}
    return {"matched": worst <= tol, "max_diff": round(worst, 6),
            "lines": len(new["lines"]), "hatches": len(new["hatches"])}


def geometry_fingerprint(dxf_path: Path) -> dict:
    """Hash the section linework of a delivery DXF (appearance excluded)."""
    import ezdxf

    doc = ezdxf.readfile(str(dxf_path))
    segments = []
    hatches = []
    for entity in doc.modelspace():
        kind = entity.dxftype()
        try:
            layer = str(entity.dxf.layer)
        except Exception:
            layer = ""
        if (layer.startswith("G-ANNO") or layer.startswith("C-TOPO")
                or layer == "TERRENO" or layer in NON_PLOT_LAYERS):
            continue
        if kind == "LINE":
            start = entity.dxf.start
            end = entity.dxf.end
            a = (round(float(start.x), 5), round(float(start.y), 5))
            b = (round(float(end.x), 5), round(float(end.y), 5))
            segments.append((min(a, b), max(a, b)))
        elif kind == "HATCH":
            points = []
            for path in entity.paths:
                if hasattr(path, "vertices"):
                    for vertex in path.vertices:
                        points.append((round(float(vertex[0]), 5),
                                       round(float(vertex[1]), 5)))
                else:
                    for edge in getattr(path, "edges", []):
                        for key in ("start", "end"):
                            point = getattr(edge, key, None)
                            if point is not None:
                                points.append((round(float(point[0]), 5),
                                               round(float(point[1]), 5)))
            if points:
                hatches.append(tuple(sorted(set(points))))
    segments.sort()
    hatches.sort()
    return {
        "sha256": _sha({"lines": segments, "hatches": hatches}),
        "lines": len(segments),
        "hatches": len(hatches),
    }


def _sha(payload) -> str:
    text = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def summarize(doc) -> dict:
    """Summarize layers and hatch styles of a written DXF."""
    from collections import Counter

    layers = {}
    for layer in doc.layers:
        name = str(layer.dxf.name)
        if name not in LAYER_STYLES and not name.startswith("G-ANNO"):
            continue
        layers[name] = {
            "color": int(layer.dxf.get("color", 7)),
            "lineweight": int(layer.dxf.get("lineweight", -3)),
            "plot": int(layer.dxf.get("plot", 1)),
        }
    hatches = Counter()
    annotations = Counter()
    for entity in doc.modelspace():
        kind = entity.dxftype()
        layer = str(entity.dxf.layer)
        if kind == "HATCH":
            hatches[(layer,
                     str(entity.dxf.get("pattern_name", "")),
                     int(entity.dxf.get("color", 256)))] += 1
        elif layer.startswith(("G-ANNO", "A-FLOR")):
            annotations[(layer, kind)] += 1
    return {
        "layers": layers,
        "hatches": {"|".join(map(str, key)): value
                    for key, value in sorted(hatches.items())},
        "annotations": {"|".join(key): value
                        for key, value in sorted(annotations.items())},
    }
