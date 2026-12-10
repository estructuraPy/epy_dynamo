"""Terrain helpers for epy_dynamo: crown axis and section marks."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np


def _load_axis(path: Path) -> np.ndarray:
    doc = json.loads(path.read_text(encoding="utf-8-sig"))
    points = doc.get("puntos") or doc.get("points") or []
    return np.asarray(points, float)[:, :2]


def derive_crown_axis(mesh_path: Path, rough_axis_path: Path,
                      out_path: Path, band: float = 0.6,
                      half: float = 4.0, simplify: float = 0.30) -> dict:
    """Derive the axis along the calzada crown (highest points)."""
    mesh = json.loads(Path(mesh_path).read_text(encoding="utf-8-sig"))
    road = next((data for name, data in mesh.get("layers", {}).items()
                 if name.upper().startswith("C-ROAD")), None)
    if road is None:
        raise ValueError("no C-ROAD layer")
    verts = np.asarray(road["vertices"], float)
    axis = _load_axis(Path(rough_axis_path))
    cum = np.concatenate([[0.0], np.cumsum(
        np.linalg.norm(np.diff(axis, axis=0), axis=1))])
    count = len(verts)
    station = np.zeros(count)
    lateral = np.zeros(count)
    best = np.full(count, np.inf)
    for i in range(len(axis) - 1):
        a, b = axis[i], axis[i + 1]
        ab = b - a
        l2 = float(ab @ ab)
        if l2 < 1e-12:
            continue
        t = np.clip(((verts[:, :2] - a) @ ab) / l2, 0.0, 1.0)
        proj = a + t[:, None] * ab
        d = np.linalg.norm(verts[:, :2] - proj, axis=1)
        mask = d < best
        best[mask] = d[mask]
        station[mask] = cum[i] + t[mask] * np.sqrt(l2)
        sign = np.sign(ab[0] * (verts[:, 1] - a[1])
                       - ab[1] * (verts[:, 0] - a[0]))
        lateral[mask] = (sign * d)[mask]
    crown = []
    for st in np.arange(0.0, cum[-1], 1.0):
        mask = (np.abs(station - st) <= band) & (np.abs(lateral) <= half)
        if not mask.any():
            continue
        idx = np.where(mask)[0][np.argmax(verts[mask, 2])]
        crown.append((float(st), float(verts[idx, 0]), float(verts[idx, 1]),
                      float(verts[idx, 2])))
    if len(crown) < 10:
        raise ValueError("sin corona")
    arr = np.array([[c[1], c[2], c[3]] for c in crown])
    window = min(9, (len(arr) // 2) * 2 + 1)
    kernel = np.ones(window) / window
    smoothed = np.vstack([np.convolve(arr[:, k], kernel, mode="same")
                          for k in range(3)]).T
    edge = window // 2
    smoothed = smoothed[edge:len(smoothed) - edge]

    def rdp(points, eps):
        if len(points) < 3:
            return points
        start, end = points[0], points[-1]
        vec = end - start
        norm = np.linalg.norm(vec)
        dmax, index = 0.0, 0
        for i in range(1, len(points) - 1):
            if norm < 1e-9:
                d = np.linalg.norm(points[i] - start)
            else:
                d = abs(np.cross(vec, points[i] - start)) / norm
            if d > dmax:
                dmax, index = d, i
        if dmax > eps:
            left = rdp(points[:index + 1], eps)
            right = rdp(points[index:], eps)
            return np.vstack([left[:-1], right])
        return np.array([start, end])

    simplified = rdp(smoothed[:, :2], simplify)
    points = []
    for p in simplified:
        idx = int(np.argmin(np.linalg.norm(smoothed[:, :2] - p, axis=1)))
        points.append([round(float(p[0]), 6), round(float(p[1]), 6),
                       round(float(smoothed[idx, 2]), 6)])
    length = float(np.sum(np.linalg.norm(np.diff(
        np.array(points)[:, :2], axis=0), axis=1)))
    payload = {"method": "crown", "length": round(length, 3),
               "points": points,
               "z_min": round(float(smoothed[:, 2].min()), 3),
               "z_max": round(float(smoothed[:, 2].max()), 3)}
    Path(out_path).write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                              encoding="utf-8")
    return payload


def extract_section_marks(reference_dir: Path, axis_path: Path,
                          out_path: Path, scales=(1.0, 0.001, 1000.0)) -> dict:
    """Locate the section/cut symbols in the plan sheets on the axis."""
    import ezdxf

    axis = _load_axis(Path(axis_path))
    cum = np.concatenate([[0.0], np.cumsum(
        np.linalg.norm(np.diff(axis, axis=0), axis=1))])

    def station_of(px, py):
        point = np.array([px, py])
        best_d, best_s = np.inf, 0.0
        for i in range(len(axis) - 1):
            a, b = axis[i], axis[i + 1]
            ab = b - a
            l2 = float(ab @ ab)
            if l2 < 1e-12:
                continue
            t = max(0.0, min(1.0, float((point - a) @ ab / l2)))
            proj = a + t * ab
            d = float(np.linalg.norm(point - proj))
            if d < best_d:
                best_d = d
                best_s = float(cum[i] + t * np.sqrt(l2))
        return best_s, best_d

    marks = []
    for dxf in sorted(Path(reference_dir).rglob("C-*.dxf")):
        try:
            doc = ezdxf.readfile(str(dxf))
        except Exception:
            continue
        for entity in doc.modelspace():
            if entity.dxftype() != "INSERT":
                continue
            name = str(entity.dxf.name or "")
            upper = name.upper()
            if not ("SECCIÓN" in upper or "SECCION" in upper
                    or "LINEA DE CORTE" in upper or "LÍNEA DE CORTE" in upper
                    or "LINEACORTE" in upper):
                continue
            x, y = float(entity.dxf.insert.x), float(entity.dxf.insert.y)
            best = None
            for scale in scales:
                st, d = station_of(x * scale, y * scale)
                if best is None or d < best[2]:
                    best = (st, scale, d)
            if best is None or best[2] > 30.0:
                continue
            kind = "cut" if "CORTE" in upper else "section"
            marks.append({"file": dxf.name, "kind": kind,
                          "x": round(x, 3), "y": round(y, 3),
                          "scale": best[1], "station": round(best[0], 2),
                          "dist": round(best[2], 2)})
    payload = {"marks": marks}
    Path(out_path).write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                              encoding="utf-8")
    return payload



def extract_section_details(reference_dir: Path, out_path: Path) -> dict:
    """Extract the section-detail blocks left in the reference DWGs."""
    import ezdxf

    details, seen = [], set()
    for dxf_path in sorted(Path(reference_dir).rglob("C-3*.dxf")):
        try:
            doc = ezdxf.readfile(str(dxf_path))
        except Exception:
            continue
        for entity in doc.modelspace():
            if entity.dxftype() != "INSERT":
                continue
            name = str(entity.dxf.name or "")
            upper = name.upper()
            if not ("SECCIÓN TRANSVERSAL" in upper
                    or "SECCION TRANSVERSAL" in upper
                    or "DETALLE DE ADOQU" in upper):
                continue
            if name in seen:
                continue
            seen.add(name)
            block = doc.blocks.get(name)
            if block is None:
                continue
            lines, hatches = [], 0
            for child in block:
                kind = child.dxftype()
                if kind == "LINE":
                    try:
                        lines.append([round(float(child.dxf.start.x), 4),
                                      round(float(child.dxf.start.y), 4),
                                      round(float(child.dxf.end.x), 4),
                                      round(float(child.dxf.end.y), 4)])
                    except Exception:
                        continue
                elif kind in ("LWPOLYLINE", "POLYLINE"):
                    try:
                        pts = [(round(float(p[0]), 4), round(float(p[1]), 4))
                               for p in child.get_points("xy")]
                        for a, b in zip(pts, pts[1:]):
                            lines.append([a[0], a[1], b[0], b[1]])
                    except Exception:
                        continue
                elif kind == "HATCH":
                    hatches += 1
            if lines:
                details.append({
                    "file": dxf_path.stem,
                    "block": name,
                    "kind": "detail" if "ADOQU" in upper else "section",
                    "lines": len(lines),
                    "hatches": hatches,
                    "geometry": lines,
                })
    payload = {"details": details, "count": len(details)}
    Path(out_path).write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                              encoding="utf-8")
    return payload



def _profile_from_segments(segments) -> tuple[np.ndarray, np.ndarray] | None:
    """Top profile (offset -> z) from 2-point segments."""
    prof = {}
    for item in segments:
        if len(item) != 2:
            continue
        (o1, z1), (o2, z2) = item
        steps = max(1, int(abs(o2 - o1) / 0.05))
        for k in range(steps + 1):
            t = k / steps
            key = round((o1 + (o2 - o1) * t) / 0.05) * 0.05
            z = z1 + (z2 - z1) * t
            prof[key] = max(prof.get(key, -1e12), z)
    if len(prof) < 8:
        return None
    offsets = np.array(sorted(prof))
    return offsets, np.array([prof[o] for o in offsets])


def _profile_from_lines(geometry) -> tuple[np.ndarray, np.ndarray] | None:
    """Top profile from detail lines (model mm) with local offset."""
    segs = [((g[0] / 1000.0, g[1] / 1000.0),
             (g[2] / 1000.0, g[3] / 1000.0)) for g in geometry]
    result = _profile_from_segments(segs)
    if result is None:
        return None
    offsets, zs = result
    offsets = offsets - offsets[np.argmax(zs)]
    return offsets, zs - zs.max()


def compare_sections(marked_path: Path, details_path: Path,
                     out_path: Path) -> dict:
    """Compare each marked Civil section with the Revit detail templates."""
    marked = json.loads(Path(marked_path).read_text(encoding="utf-8-sig"))
    details = json.loads(Path(details_path).read_text(encoding="utf-8-sig"))
    profiles = {}
    for detail in details.get("details", []):
        name = detail.get("block", "")
        kind = next((token for token in ("1-1", "2-2", "3-3", "4-4", "5-5")
                     if token in name), None)
        if kind is None:
            continue
        result = _profile_from_lines(detail.get("geometry", []))
        if result is None:
            continue
        profiles.setdefault(kind, []).append(result)
    rows = []
    for section in marked.get("stations", []):
        chains = (section.get("layers") or {}).get("C-ROAD-____-OTLN") or []
        segments = []
        for chain in chains:
            for a, b in zip(chain, chain[1:]):
                segments.append([a, b])
        result = _profile_from_segments(segments)
        if result is None:
            rows.append({"station": section.get("station"), "type": None,
                         "within2cm": None, "rmse": None})
            continue
        offsets, zs = result
        zs = zs - zs.max()
        best = None
        for kind, candidates in profiles.items():
            for part_offsets, part_zs in candidates:
                lo = max(float(offsets.min()), float(part_offsets.min()))
                hi = min(float(offsets.max()), float(part_offsets.max()))
                if hi - lo < 2.0:
                    continue
                grid = np.arange(lo, hi, 0.10)
                a = np.interp(grid, offsets, zs)
                b = np.interp(grid, part_offsets, part_zs)
                rmse = float(np.sqrt(np.mean((a - b) ** 2)))
                within = float(np.mean(np.abs(a - b) <= 0.02))
                if best is None or within > best[2]:
                    best = (kind, rmse, within)
        rows.append({"station": section.get("station"),
                     "type": best[0] if best else None,
                     "rmse": round(best[1], 4) if best else None,
                     "within2cm": round(best[2], 4) if best else None})
    payload = {"sections": rows}
    Path(out_path).write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                              encoding="utf-8")
    return payload



def calibrate_marks(marked_path: Path, details_path: Path, out_path: Path,
                    max_shift: float = 2.5, step: float = 0.05) -> dict:
    """Propose a lateral/vertical shift per marked section to match Revit."""
    marked = json.loads(Path(marked_path).read_text(encoding="utf-8-sig"))
    details = json.loads(Path(details_path).read_text(encoding="utf-8-sig"))
    profiles = {}
    for detail in details.get("details", []):
        name = detail.get("block", "")
        kind = next((token for token in ("1-1", "2-2", "3-3", "4-4", "5-5")
                     if token in name), None)
        if kind is None:
            continue
        result = _profile_from_lines(detail.get("geometry", []))
        if result is not None:
            profiles.setdefault(kind, []).append(result)
    rows = []
    for section in marked.get("stations", []):
        chains = (section.get("layers") or {}).get("C-ROAD-____-OTLN") or []
        segments = []
        for chain in chains:
            for a, b in zip(chain, chain[1:]):
                segments.append([a, b])
        result = _profile_from_segments(segments)
        station = section.get("station")
        if result is None:
            rows.append({"station": station, "type": None, "dx": None,
                         "dz": None, "within2cm": None})
            continue
        offsets, zs = result
        zs = zs - zs.max()
        best = None
        for kind, candidates in profiles.items():
            for part_offsets, part_zs in candidates:
                for dx in np.arange(-max_shift, max_shift + step, step):
                    lo = max(float(offsets.min()), float(part_offsets.min()) + dx)
                    hi = min(float(offsets.max()), float(part_offsets.max()) + dx)
                    if hi - lo < 2.0:
                        continue
                    grid = np.arange(lo, hi, 0.10)
                    a = np.interp(grid, offsets, zs)
                    b = np.interp(grid - dx, part_offsets, part_zs)
                    dz = float(np.median(a - b))
                    rmse = float(np.sqrt(np.mean((a - b - dz) ** 2)))
                    within = float(np.mean(np.abs(a - b - dz) <= 0.02))
                    if best is None or within > best[3]:
                        best = (kind, float(dx), dz, within, rmse)
        rows.append({"station": station, "type": best[0] if best else None,
                     "dx": round(best[1], 3) if best else None,
                     "dz": round(best[2], 3) if best else None,
                     "within2cm": round(best[3], 4) if best else None,
                     "rmse": round(best[4], 4) if best else None})
    payload = {"sections": rows}
    Path(out_path).write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                              encoding="utf-8")
    return payload



def axis_from_marks(calibration_path: Path, crown_path: Path,
                    out_path: Path, damping: float = 0.6) -> dict:
    """Apply the per-mark lateral/vertical corrections to the crown axis."""
    calibration = json.loads(Path(calibration_path).read_text(
        encoding="utf-8-sig"))
    crown = json.loads(Path(crown_path).read_text(encoding="utf-8-sig"))
    rows = [row for row in calibration.get("sections", [])
            if row.get("dx") is not None]
    points = np.asarray(crown.get("points", []), float)
    if not rows or len(points) < 2:
        payload = {"method": "crown+marks", "points": crown.get("points", []),
                   "length": crown.get("length"), "applied": 0}
        Path(out_path).write_text(json.dumps(payload, ensure_ascii=False,
                                             indent=1), encoding="utf-8")
        return payload
    stations = np.array([float(row["station"]) for row in rows])
    dx = np.array([float(row["dx"]) for row in rows])
    dz = np.array([float(row["dz"]) for row in rows])
    cumulative = np.concatenate([[0.0], np.cumsum(
        np.linalg.norm(np.diff(points[:, :2], axis=0), axis=1))])
    result = []
    for i in range(len(points)):
        station = float(cumulative[i])
        lateral = float(np.interp(station, stations, dx)) * damping
        vertical = float(np.interp(station, stations, dz)) * damping
        if i < len(points) - 1:
            tangent = points[i + 1, :2] - points[i, :2]
        else:
            tangent = points[i, :2] - points[i - 1, :2]
        norm = np.linalg.norm(tangent)
        tangent = tangent / norm if norm > 1e-9 else np.array([1.0, 0.0])
        normal = np.array([-tangent[1], tangent[0]])
        shifted = points[i, :2] + lateral * normal
        z = (points[i, 2] if points.shape[1] > 2 else 0.0) + vertical
        result.append([round(float(shifted[0]), 6), round(float(shifted[1]), 6),
                       round(float(z), 6)])
    length = float(np.sum(np.linalg.norm(np.diff(
        np.array(result)[:, :2], axis=0), axis=1)))
    payload = {"method": "crown+marks", "length": round(length, 3),
               "points": result, "applied": len(rows)}
    Path(out_path).write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                              encoding="utf-8")
    return payload



def extract_full_sections(reference_dir: Path, out_path: Path) -> dict:
    """Extract the full section drawings (model-space frames) as templates."""
    import ezdxf

    sections = []
    for dxf_path in sorted(Path(reference_dir).rglob("C-3*.dxf")):
        try:
            doc = ezdxf.readfile(str(dxf_path))
        except Exception:
            continue
        lines = []
        for e in doc.modelspace():
            if e.dxftype() != "LINE" or e.dxf.layer != "A-DETL-THIN":
                continue
            lines.append((float(e.dxf.start.x), float(e.dxf.start.y),
                          float(e.dxf.end.x), float(e.dxf.end.y)))
        horizontals = [(x1, y1, x2, y2) for x1, y1, x2, y2 in lines
                       if abs(y2 - y1) < 0.5 and abs(x2 - x1) > 10000.0]
        groups = {}
        for x1, y1, x2, y2 in horizontals:
            key = (round(min(x1, x2) / 10.0), round(max(x1, x2) / 10.0))
            groups.setdefault(key, []).append((x1, y1, x2, y2))
        for items in groups.values():
            if len(items) < 2:
                continue
            xmin = min(min(i[0], i[2]) for i in items)
            xmax = max(max(i[0], i[2]) for i in items)
            ys = [i[1] for i in items]
            ymin, ymax = min(ys), max(ys)
            inside = [ln for ln in lines
                      if xmin - 200 <= max(ln[0], ln[2])
                      and min(ln[0], ln[2]) <= xmax + 200
                      and ymin - 200 <= max(ln[1], ln[3])
                      and min(ln[1], ln[3]) <= ymax + 200
                      and not (abs(ln[0] - ln[2]) > 10000.0
                               and abs(ln[1] - ln[3]) < 0.5)]
            if len(inside) < 20:
                continue
            # normalize: x to local offset (center = crown), y to meters above base
            xs = [v for ln in inside for v in (ln[0], ln[2])]
            ys2 = [v for ln in inside for v in (ln[1], ln[3])]
            zmax = max(ys2)
            crown = [(x, z) for ln in inside
                     for (x, z) in ((ln[0], ln[1]), (ln[2], ln[3]))]
            crown_pts = [x for (x, z) in crown if z == zmax]
            xc = crown_pts[0] if crown_pts else sum(xs) / len(xs)
            geometry = [[round((a - xc) / 1000.0, 4), round((b - zmax) / 1000.0, 4),
                         round((c - xc) / 1000.0, 4), round((d - zmax) / 1000.0, 4)]
                        for a, b, c, d in inside]
            sections.append({"file": dxf_path.stem, "geometry": geometry,
                             "lines": len(inside), "width_m": round((xmax - xmin) / 1000.0, 2)})
    payload = {"sections": sections, "count": len(sections)}
    Path(out_path).write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                              encoding="utf-8")
    return payload



def write_replica_dxf(full_path: Path, marked_path: Path, out_path: Path,
                      count: int = 6) -> dict:
    """Overlay DXF: Civil section vs full Revit section, normalized to crown."""
    import ezdxf

    full = json.loads(Path(full_path).read_text(encoding="utf-8-sig"))
    marked = json.loads(Path(marked_path).read_text(encoding="utf-8-sig"))
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 6
    doc.layers.add("CIVIL", color=1)
    doc.layers.add("REVIT", color=5)
    doc.layers.add("TEXT", color=7)
    msp = doc.modelspace()
    sections = full.get("sections", [])
    stations = marked.get("stations", [])
    rows = []
    for index, section in enumerate(stations[:count]):
        chains = (section.get("layers") or {}).get("C-ROAD-____-OTLN") or []
        points = []
        for chain in chains:
            points.extend(chain)
        if len(points) < 2:
            continue
        zs = [p[1] for p in points]
        zmax = max(zs)
        crown = [p for p in points if p[1] == zmax]
        xc = float(crown[0][0]) if crown else sum(p[0] for p in points) / len(points)
        geox = [v for row in sections[index]["geometry"] for v in (row[0], row[2])] if index < len(sections) else [0.0]
        geoz = [v for row in sections[index]["geometry"] for v in (row[1], row[3])] if index < len(sections) else [0.0]
        gzmax = max(geoz)
        gx_crown = [row[0] if row[1] == gzmax else row[2]
                    for row in (sections[index]["geometry"] if index < len(sections) else [])
                    if row[1] == gzmax or row[3] == gzmax]
        xg = float(gx_crown[0]) if gx_crown else (sum(geox) / len(geox) if geox else 0.0)
        y0 = -index * 25.0
        for chain in chains:
            pts = [(float(o - xc), float(z - zmax) + y0) for o, z in chain]
            if len(pts) >= 2:
                msp.add_lwpolyline(pts, dxfattribs={"layer": "CIVIL"})
        if index < len(sections):
            for x1, y1, x2, y2 in sections[index]["geometry"]:
                msp.add_line((x1 - xg, y1 + y0), (x2 - xg, y2 + y0),
                             dxfattribs={"layer": "REVIT"})
        msp.add_text("S%02d st=%.1f" % (index, float(section.get("station", 0.0))),
                     dxfattribs={"height": 0.6}).set_placement((8.0, y0 + 1.5))
        rows.append({"index": index, "station": section.get("station"),
                     "civil_pts": len(points),
                     "revit_lines": len(sections[index]["geometry"])
                     if index < len(sections) else 0})
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    doc.saveas(str(out_path))
    return {"sections": rows, "path": str(out_path)}



def compare_full_sections(marked_path: Path, full_path: Path, out_path: Path,
                          cell: float = 0.02, tol: float = 0.02) -> dict:
    """Full-section similarity: Revit pixels covered by the Civil section."""
    import numpy as np
    from scipy import ndimage

    marked = json.loads(Path(marked_path).read_text(encoding="utf-8-sig"))
    full = json.loads(Path(full_path).read_text(encoding="utf-8-sig"))
    sections = full.get("sections", [])
    results = []
    for index, section in enumerate(marked.get("stations", [])):
        chains = (section.get("layers") or {}).get("C-ROAD-____-OTLN") or []
        station = section.get("station")
        if not chains or index >= len(sections):
            results.append({"index": index, "station": station,
                            "score": None})
            continue
        points = [p for chain in chains for p in chain]
        zmax = max(p[1] for p in points)
        crown = [p for p in points if p[1] == zmax]
        xc = float(crown[0][0]) if crown else sum(p[0] for p in points) / len(points)
        geo = sections[index]["geometry"]
        gx = [v for row in geo for v in (row[0], row[2])]
        gz = [v for row in geo for v in (row[1], row[3])]
        x0 = min(min(p[0] for p in points), min(gx)) - 0.5
        x1 = max(max(p[0] for p in points), max(gx)) + 0.5
        z0 = min(min(p[1] - zmax for p in points), min(gz)) - 0.5
        z1 = max(0.0, max(gz)) + 0.5
        nx = int((x1 - x0) / cell) + 1
        nz = int((z1 - z0) / cell) + 1
        if nx <= 0 or nz <= 0 or nx * nz > 40_000_000:
            results.append({"index": index, "station": station, "score": None})
            continue
        def raster(segments):
            mask = np.zeros((nz, nx), bool)
            for a, b in segments:
                steps = int(max(abs(b[0] - a[0]), abs(b[1] - a[1])) / cell) + 1
                for k in range(steps + 1):
                    t = k / steps
                    x = a[0] + t * (b[0] - a[0])
                    z = a[1] + t * (b[1] - a[1])
                    ix = int(round((x - x0) / cell))
                    iz = int(round((z - z0) / cell))
                    if 0 <= ix < nx and 0 <= iz < nz:
                        mask[iz, ix] = True
            return mask
        civil_segments = []
        for chain in chains:
            for a, b in zip(chain, chain[1:]):
                civil_segments.append(((a[0] - xc, a[1] - zmax), (b[0] - xc, b[1] - zmax)))
        revit_segments = [((row[0], row[1]), (row[2], row[3])) for row in geo]
        civil = raster(civil_segments)
        revit = raster(revit_segments)
        if not civil.any() or not revit.any():
            results.append({"index": index, "station": station, "score": None})
            continue
        distance = ndimage.distance_transform_edt(~civil) * cell
        score = float((distance[revit] <= tol).mean())
        results.append({"index": index, "station": station,
                        "score": round(score, 4),
                        "revit_px": int(revit.sum()),
                        "civil_px": int(civil.sum())})
    payload = {"sections": results}
    Path(out_path).write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                              encoding="utf-8")
    return payload
