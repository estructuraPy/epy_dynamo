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
        segments_data = section.get("segments_data")
        if segments_data:
            chains = [[[row[0], row[1]], [row[2], row[3]]]
                      for row in segments_data]
        else:
            chains = (section.get("layers") or {}).get(
                "C-ROAD-____-OTLN") or []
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
    """Extract the real sections (per-sheet frames) with lines and hatches."""
    import ezdxf
    from epy_dynamo._autonomy import process

    sections = []
    for dxf_path in sorted(Path(reference_dir).rglob("C-30*.dxf")):
        try:
            doc = ezdxf.readfile(str(dxf_path))
        except Exception:
            continue
        try:
            refs = process.reference_sections(dxf_path)
        except Exception:
            refs = []
        if not refs:
            continue
        msp = doc.modelspace()
        entities = list(msp)
        for index, ref in enumerate(refs):
            frame = ref.get("frame")
            if not frame:
                continue
            xmin, xmax, ymin, ymax = [float(v) for v in frame]
            lines = []
            for entity in entities:
                if entity.dxftype() != "LINE":
                    continue
                try:
                    x1, y1 = float(entity.dxf.start.x), float(entity.dxf.start.y)
                    x2, y2 = float(entity.dxf.end.x), float(entity.dxf.end.y)
                except Exception:
                    continue
                if max(x1, x2) < xmin - 200 or min(x1, x2) > xmax + 200:
                    continue
                if max(y1, y2) < ymin - 200 or min(y1, y2) > ymax + 200:
                    continue
                if abs(y2 - y1) < 0.5 and abs(x2 - x1) > 10000.0:
                    continue
                if abs(x2 - x1) < 1.0:
                    continue
                lines.append([round(x1, 3), round(y1, 3),
                              round(x2, 3), round(y2, 3)])
            hatches = []
            for entity in entities:
                if entity.dxftype() != "HATCH":
                    continue
                vertices = []
                hatch_segments = []
                try:
                    from ezdxf.entities.boundary_paths import LineEdge
                    for path in entity.paths:
                        for edge in path.edges:
                            if not isinstance(edge, LineEdge):
                                continue
                            a = (float(edge.start[0]), float(edge.start[1]))
                            b = (float(edge.end[0]), float(edge.end[1]))
                            vertices.extend([a, b])
                            hatch_segments.append([a[0], a[1], b[0], b[1]])
                except Exception:
                    continue
                if not vertices:
                    continue
                xs = [v[0] for v in vertices]
                ys = [v[1] for v in vertices]
                if max(xs) < xmin - 200 or min(xs) > xmax + 200:
                    continue
                if max(ys) < ymin - 200 or min(ys) > ymax + 200:
                    continue
                try:
                    pattern = str(entity.dxf.pattern_name)
                except Exception:
                    pattern = ""
                hatches.append({"pattern": pattern,
                                "vertices": [[round(x, 3), round(y, 3)]
                                             for x, y in vertices],
                                "segments": [[round(v, 3) for v in seg]
                                             for seg in hatch_segments]})
            if len(lines) < 5:
                continue
            station_labels = []
            for entity in entities:
                if entity.dxftype() not in ("TEXT", "MTEXT"):
                    continue
                try:
                    text = entity.dxf.text if entity.dxftype() == "TEXT" else entity.text
                    value = float(str(text).strip())
                    x = float(entity.dxf.insert.x)
                except Exception:
                    continue
                if (20.0 < value < 1000.0
                        and xmin - 1500 <= x <= xmax + 1500):
                    station_labels.append(value)
            station = (float(np.median(station_labels))
                       if station_labels else None)
            all_segments = list(lines)
            for hatch in hatches:
                all_segments.extend(hatch.get("segments") or [])
            xs = [v for ln in all_segments for v in (ln[0], ln[2])]
            ys = [v for ln in all_segments for v in (ln[1], ln[3])]
            zmax = max(ys)
            crown_xs = []
            for ln in all_segments:
                if ln[1] >= zmax - 0.001:
                    crown_xs.append(ln[0])
                elif ln[3] >= zmax - 0.001:
                    crown_xs.append(ln[2])
            xc = float(np.median(crown_xs)) if crown_xs else sum(xs) / len(xs)
            normalized = [[round((ln[0] - xc) / 1000.0, 4),
                           round((ln[1] - zmax) / 1000.0, 4),
                           round((ln[2] - xc) / 1000.0, 4),
                           round((ln[3] - zmax) / 1000.0, 4)]
                          for ln in all_segments]
            sections.append({"file": dxf_path.stem, "index": index,
                             "station": station,
                             "frame": [round(xmin, 1), round(xmax, 1),
                                       round(ymin, 1), round(ymax, 1)],
                             "lines": lines, "hatches": hatches,
                             "geometry": normalized})
    payload = {"sections": sections, "count": len(sections)}
    Path(out_path).write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                              encoding="utf-8")
    return payload


def write_replica_dxf(full_path: Path, marked_path: Path, out_path: Path,
                      count: int = 60) -> dict:
    """Draw the full Revit sections (the deliverable) at the marked stations."""
    import ezdxf

    full = json.loads(Path(full_path).read_text(encoding="utf-8-sig"))
    marked = json.loads(Path(marked_path).read_text(encoding="utf-8-sig"))
    sections = full.get("sections", [])
    stations = marked.get("stations", [])
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 6
    doc.layers.add("SECCION", color=7)
    doc.layers.add("CIVIL", color=1)
    doc.layers.add("TEXT", color=8)
    msp = doc.modelspace()
    rows = []
    limit = min(len(sections), count)
    for index in range(limit):
        geometry = sections[index].get("geometry") or []
        if not geometry:
            continue
        zs = [v for row in geometry for v in (row[1], row[3])]
        zmax = max(zs)
        crown = [(row[0], row[1]) for row in geometry
                 if row[1] == zmax] + [(row[2], row[3]) for row in geometry
                 if row[3] == zmax]
        xc = crown[0][0] if crown else sum(
            v for row in geometry for v in (row[0], row[2])) / (2 * len(geometry))
        y0 = -index * 25.0
        for x1, y1, x2, y2 in geometry:
            msp.add_line((x1 - xc, y1 - zmax + y0),
                         (x2 - xc, y2 - zmax + y0),
                         dxfattribs={"layer": "SECCION"})
        station = stations[index].get("station") if index < len(stations) else None
        label = "S%02d" % index
        if station is not None:
            label += " st=%.1f" % float(station)
        msp.add_text(label, dxfattribs={"height": 0.6}).set_placement(
            (9.0, y0 + 1.5))
        rows.append({"index": index, "stations": station,
                     "revit_lines": len(geometry)})
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    doc.saveas(str(out_path))
    return {"sections": rows, "path": str(out_path)}


def compare_full_sections(marked_path: Path, full_path: Path, out_path: Path,
                          cell: float = 0.02, tol: float = 0.01) -> dict:
    """Full-section similarity: Revit pixels covered by the Civil section."""
    import numpy as np
    from scipy import ndimage

    marked = json.loads(Path(marked_path).read_text(encoding="utf-8-sig"))
    full = json.loads(Path(full_path).read_text(encoding="utf-8-sig"))
    sections = full.get("sections", [])
    results = []
    for index, section in enumerate(marked.get("stations", [])):
        segments_data = section.get("segments_data")
        if segments_data:
            chains = [[[row[0], row[1]], [row[2], row[3]]]
                      for row in segments_data]
        else:
            chains = (section.get("layers") or {}).get(
                "C-ROAD-____-OTLN") or []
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



def _raster_segments(segments, x0, z0, nx, nz, cell):
    import numpy as np
    mask = np.zeros((nz, nx), bool)
    for a, b in segments:
        steps = int(max(abs(b[0] - a[0]), abs(b[1] - a[1])) / cell) + 1
        for k in range(steps + 1):
            t = k / steps
            ix = int(round((a[0] + t * (b[0] - a[0]) - x0) / cell))
            iz = int(round((a[1] + t * (b[1] - a[1]) - z0) / cell))
            if 0 <= ix < nx and 0 <= iz < nz:
                mask[iz, ix] = True
    return mask


def evidence_calibration(marked_path: Path, full_path: Path,
                         out_dxf: Path, out_json: Path,
                         cell: float = 0.02) -> dict:
    """Calibration evidence: Civil full section vs the best Revit section."""
    import ezdxf
    import numpy as np
    from scipy import ndimage

    marked = json.loads(Path(marked_path).read_text(encoding="utf-8-sig"))
    full = json.loads(Path(full_path).read_text(encoding="utf-8-sig"))
    sections = full.get("sections", [])
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 6
    doc.layers.add("CIVIL", color=1)
    doc.layers.add("REVIT", color=5)
    doc.layers.add("TEXT", color=7)
    msp = doc.modelspace()
    rows = []
    stations = marked.get("stations", [])
    for index, station_doc in enumerate(stations):
        data = station_doc.get("segments_data") or []
        if not data:
            rows.append({"station": station_doc.get("station"),
                         "revit": None, "within2cm": None})
            continue
        seg = np.asarray(data, float)
        zmax = float(seg[:, [1, 3]].max())
        flat = ([(seg[i, 0], seg[i, 1]) for i in range(len(seg))]
                + [(seg[i, 2], seg[i, 3]) for i in range(len(seg))])
        crown = [p[0] for p in flat if p[1] >= zmax - 0.001]
        xc = float(np.median(crown)) if crown else float(seg[:, [0, 2]].mean())
        civil = [((seg[i, 0] - xc, seg[i, 1] - zmax),
                  (seg[i, 2] - xc, seg[i, 3] - zmax))
                 for i in range(len(seg))]
        best = None
        for j, rev in enumerate(sections):
            geo = rev.get("geometry") or []
            if len(geo) < 5:
                continue
            g = np.asarray(geo, float)
            gz = float(g[:, [1, 3]].max())
            gflat = ([(g[i, 0], g[i, 1]) for i in range(len(g))]
                     + [(g[i, 2], g[i, 3]) for i in range(len(g))])
            gcrown = [p[0] for p in gflat if p[1] >= gz - 0.001]
            gxc = float(np.median(gcrown)) if gcrown else float(g[:, [0, 2]].mean())
            revit = [((g[i, 0] - gxc, g[i, 1] - gz),
                      (g[i, 2] - gxc, g[i, 3] - gz))
                     for i in range(len(g))]
            mid = civil + revit
            x0 = min(min(a[0], b[0]) for a, b in mid) - 0.5
            x1 = max(max(a[0], b[0]) for a, b in mid) + 0.5
            z0 = min(min(a[1], b[1]) for a, b in mid) - 0.5
            z1 = max(max(a[1], b[1]) for a, b in mid) + 0.5
            nx = int((x1 - x0) / cell) + 1
            nz = int((z1 - z0) / cell) + 1
            if nx * nz > 40_000_000:
                continue
            civ = _raster_segments(civil, x0, z0, nx, nz, cell)
            rev_mask = _raster_segments(revit, x0, z0, nx, nz, cell)
            if not civ.any() or not rev_mask.any():
                continue
            dist = ndimage.distance_transform_edt(~civ) * cell
            within = float((dist[rev_mask] <= 0.02).mean())
            # buscar el desplazamiento lateral que maximiza el ajuste
            best_dx = 0.0
            for dx in range(-12, 13):
                shifted = [((a[0] + dx * cell, a[1]), (b[0] + dx * cell, b[1]))
                           for a, b in revit]
                rm = _raster_segments(shifted, x0, z0, nx, nz, cell)
                if not rm.any():
                    continue
                w = float((dist[rm] <= 0.02).mean())
                if w > within:
                    within, best_dx = w, dx * cell
            if best is None or within > best[0]:
                best = (within, j, revit, best_dx)
        if best is None:
            rows.append({"station": station_doc.get("station"),
                         "revit": None, "within2cm": None})
            continue
        within, j, revit, best_dx = best
        y0 = -index * 25.0
        for a, b in civil:
            msp.add_line((a[0], a[1] + y0), (b[0], b[1] + y0),
                         dxfattribs={"layer": "CIVIL"})
        for a, b in revit:
            msp.add_line((a[0] + best_dx, a[1] + y0),
                         (b[0] + best_dx, b[1] + y0),
                         dxfattribs={"layer": "REVIT"})
        msp.add_text("S%02d st=%.1f within=%.1f%%" % (
            index, float(station_doc.get("station", 0.0)), 100 * within),
            dxfattribs={"height": 0.7}).set_placement((9.0, y0 + 2.0))
        rows.append({"station": station_doc.get("station"), "revit": j,
                     "within2cm": round(within, 4),
                     "dx": round(float(best_dx), 3)})
    Path(out_dxf).parent.mkdir(parents=True, exist_ok=True)
    doc.saveas(str(out_dxf))
    passed = sum(1 for row in rows
                 if row["within2cm"] is not None and row["within2cm"] >= 0.95)
    payload = {"sections": rows, "passed": passed, "total": len(rows),
               "dxf": str(out_dxf)}
    Path(out_json).write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                              encoding="utf-8")
    return payload


def cut_marked_sections(mesh_path: Path, axis_path: Path,
                        stations_path: Path, out_path: Path,
                        half: float = 12.0, step: float = 0.05,
                        layers=("C-ROAD",)) -> dict:
    """Full-width Civil section at each marked station (all mesh layers)."""
    import numpy as np
    from epy_dynamo._autonomy import process

    mesh = json.loads(Path(mesh_path).read_text(encoding="utf-8-sig"))
    vertices, triangles, offset = [], [], 0
    for name, layer in mesh.get("layers", {}).items():
        if layers and not any(name.upper().startswith(prefix)
                              for prefix in layers):
            continue
        v = np.asarray(layer.get("vertices") or [], float)
        t = np.asarray(layer.get("triangles") or [], int)
        if len(t) == 0 or len(v) == 0:
            continue
        vertices.append(v)
        triangles.append(t + offset)
        offset += len(v)
    if not vertices:
        return {"stations": []}
    verts = np.vstack(vertices)
    tris = np.vstack(triangles)
    axis_doc = json.loads(Path(axis_path).read_text(encoding="utf-8-sig"))
    axis = np.asarray(axis_doc.get("puntos") or axis_doc.get("points"),
                      float)[:, :2]
    cumulative = np.concatenate([[0.0], np.cumsum(
        np.linalg.norm(np.diff(axis, axis=0), axis=1))])
    stations_doc = json.loads(Path(stations_path).read_text(encoding="utf-8"))
    stations = sorted(float(v) for v in stations_doc.get("stations", []))
    rows = []
    for station in stations:
        if station < 0 or station > cumulative[-1]:
            continue
        point, tangent, normal = process.station_frame(axis, cumulative, station)
        segments = process.cut_layer(verts, tris, point, tangent, normal, half)
        if segments is None or len(segments) == 0:
            rows.append({"station": round(station, 2), "segments": 0})
            continue
        # segmentos como (offset, z1, offset, z2): process.cut_layer devuelve
        # tuplas (p1, p2); convertir a offset relativo al punto y cotas.
        chains = []
        for row in segments:
            chains.append([round(float(row[0]), 3), round(float(row[1]), 3),
                           round(float(row[2]), 3), round(float(row[3]), 3)])
        rows.append({"station": round(station, 2), "segments": len(chains),
                     "segments_data": chains})
    payload = {"stations": rows}
    Path(out_path).write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                              encoding="utf-8")
    return {"count": len(rows),
            "filled": sum(1 for row in rows if row["segments"] > 0)}



def canonical_section(full_path: Path, out_path: Path,
                      cell: float = 0.05, half: float = 8.0) -> dict:
    """Reference section = one REAL Revit section (most complete), not a median."""
    import numpy as np

    full = json.loads(Path(full_path).read_text(encoding="utf-8-sig"))
    candidates = [s for s in full.get("sections", [])
                  if len(s.get("geometry") or []) >= 5]
    if not candidates:
        return {"count": 0}
    ref = max(candidates, key=lambda s: len(s.get("geometry") or []))
    geo = ref["geometry"]
    prof = {}
    for x1, z1, x2, z2 in geo:
        steps = int(max(abs(x2 - x1), abs(z2 - z1)) / 0.02) + 1
        for k in range(steps + 1):
            t = k / steps
            key = round((x1 + t * (x2 - x1)) / cell) * cell
            z = z1 + t * (z2 - z1)
            prof[key] = max(prof.get(key, -1e12), z)
    grid = np.arange(-half, half + cell, cell)
    offs = np.array(sorted(prof))
    zs = np.array([prof[o] for o in offs])
    zs = zs - zs.max()
    profile = np.interp(grid, offs, zs, left=np.nan, right=np.nan)
    payload = {"source": "%s/%s" % (ref.get("file"), ref.get("index")),
               "segments": len(geo),
               "grid": [round(float(g), 3) for g in grid],
               "profile": [round(float(v), 4) for v in profile],
               "count": 1}
    Path(out_path).write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                              encoding="utf-8")
    return payload



def surface_correction(civil_path: Path, typical_path: Path,
                       out_path: Path, cell: float = 0.05) -> dict:
    """Per-station surface correction (dz per offset) vs the real reference."""
    import numpy as np

    civil = json.loads(Path(civil_path).read_text(encoding="utf-8-sig"))
    typ = json.loads(Path(typical_path).read_text(encoding="utf-8-sig"))
    grid = np.array(typ["grid"])
    tprof = np.array(typ["profile"])
    valid_t = np.isfinite(tprof)
    rows = []
    for station_doc in civil.get("stations", []):
        data = station_doc.get("segments_data") or []
        if not data:
            rows.append({"station": station_doc.get("station"),
                         "correction": None})
            continue
        seg = np.asarray(data, float)
        zmax = float(seg[:, [1, 3]].max())
        prof = {}
        for x1, z1, x2, z2 in seg:
            steps = int(max(abs(x2 - x1), abs(z2 - z1)) / 0.02) + 1
            for k in range(steps + 1):
                t = k / steps
                key = round((x1 + t * (x2 - x1)) / cell) * cell
                z = z1 + t * (z2 - z1)
                prof[key] = max(prof.get(key, -1e12), z)
        if len(prof) < 20:
            rows.append({"station": station_doc.get("station"),
                         "correction": None})
            continue
        offs = np.array(sorted(prof))
        zs = np.array([prof[o] for o in offs]) - zmax
        both = (grid >= offs.min()) & (grid <= offs.max()) & valid_t
        if both.sum() < 20:
            rows.append({"station": station_doc.get("station"),
                         "correction": None})
            continue
        a = np.interp(grid[both], offs, zs)
        b = tprof[both]
        a = a - a.mean()
        b = b - b.mean()
        corr = b - a
        within = float(np.mean(np.abs(corr) <= 0.02))
        rows.append({"station": station_doc.get("station"),
                     "within_after": round(within, 3),
                     "grid": [round(float(g), 2) for g in grid[both]],
                     "dz": [round(float(v), 4) for v in corr]})
    payload = {"sections": rows}
    Path(out_path).write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                              encoding="utf-8")
    return {"count": len(rows)}



def write_real_sections(index_path: Path, stations_path: Path | None,
                        out_dxf: Path, annotations: bool = True) -> dict:
    """Draw the COMPLETE transverse sections with the reference appearance."""
    import ezdxf

    from epy_dynamo._autonomy import appearance

    _ = stations_path
    payload = json.loads(Path(index_path).read_text(encoding="utf-8-sig"))
    sections = payload.get("sections", [])
    if not sections:
        return {"drawn": 0, "fills": 0, "annotations": 0}
    doc = ezdxf.new("R2010", setup=True)
    doc.header["$INSUNITS"] = 6
    doc.header["$LWDISPLAY"] = 1
    layers = appearance.ensure_layers(doc, payload.get("layers") or {})
    msp = doc.modelspace()
    drawn = 0
    fill_count = 0
    annotation_count = 0
    pattern_failures = 0
    for index, section in enumerate(sections):
        geometry = section.get("line_geometry") or section.get("geometry") or []
        if len(geometry) < 5:
            continue
        y0 = -index * 30.0
        for fill in section.get("fills") or []:
            loops = fill.get("loops") or []
            if not loops:
                continue
            layer = str(fill.get("layer") or "A-DETL-GENF")
            color = appearance._color(fill.get("color"))
            hatch = msp.add_hatch(
                color=color,
                dxfattribs={"layer": layer,
                            "lineweight": appearance._lineweight(
                                fill.get("lineweight"))})
            lines = fill.get("lines") or []
            if fill.get("solid") or not lines:
                hatch.set_solid_fill(color=color)
            else:
                definition = appearance.translate_pattern_definition(
                    lines, y0)
                try:
                    hatch.set_pattern_fill(
                        str(fill.get("pattern") or "ANSI31"),
                        color=color,
                        angle=float(fill.get("angle") or 0.0),
                        scale=float(fill.get("scale") or 1.0),
                        definition=definition)
                except Exception:
                    hatch.set_solid_fill(color=color)
                    pattern_failures += 1
            for loop in loops:
                points = [(float(x), float(z) + y0) for x, z in loop]
                if len(points) >= 3:
                    hatch.paths.add_polyline_path(points, is_closed=True)
            fill_count += 1
        try:
            if "TERRENO" not in doc.layers:
                doc.layers.add("TERRENO", color=3)
        except Exception:
            pass
        terrain = section.get("terrain") or {}
        if isinstance(terrain, dict):
            for fill in terrain.get("fills") or []:
                loops = fill.get("loops") or []
                if not loops:
                    continue
                layer = str(fill.get("layer") or "C-TOPO-PATT")
                color = appearance._color(fill.get("color"))
                hatch = msp.add_hatch(
                    color=color,
                    dxfattribs={"layer": layer,
                                "lineweight": appearance._lineweight(
                                    fill.get("lineweight"))})
                lines = fill.get("lines") or []
                if fill.get("solid") or not lines:
                    hatch.set_solid_fill(color=color)
                else:
                    definition = appearance.translate_pattern_definition(
                        lines, y0)
                    try:
                        hatch.set_pattern_fill(
                            str(fill.get("pattern") or "ANSI31"),
                            color=color,
                            angle=float(fill.get("angle") or 0.0),
                            scale=float(fill.get("scale") or 1.0),
                            definition=definition)
                    except Exception:
                        hatch.set_solid_fill(color=color)
                for loop in loops:
                    points = [(float(x), float(z) + y0) for x, z in loop]
                    if len(points) >= 3:
                        hatch.paths.add_polyline_path(points, is_closed=True)
            for row in terrain.get("lines") or []:
                msp.add_line(
                    (float(row[0]), float(row[1]) + y0),
                    (float(row[2]), float(row[3]) + y0),
                    dxfattribs={"layer": "TERRENO", "color": 3,
                                "lineweight": 35})
        if "A-DETL-GRID" not in doc.layers:
            try:
                doc.layers.add("A-DETL-GRID", color=8)
            except Exception:
                pass
        for row in section.get("grid") or []:
            msp.add_line(
                (float(row[0]), float(row[1]) + y0),
                (float(row[2]), float(row[3]) + y0),
                dxfattribs={"layer": "A-DETL-GRID", "color": 256,
                            "lineweight": 13})
        styles = section.get("geometry_styles") or []
        for position, row in enumerate(geometry):
            layer = styles[position] if position < len(styles) else \
                "A-DETL-THIN"
            msp.add_line(
                (float(row[0]), float(row[1]) + y0),
                (float(row[2]), float(row[3]) + y0),
                dxfattribs={"layer": layer or "A-DETL-THIN",
                            "color": 256, "lineweight": -1})
        if annotations:
            for record in section.get("annotations") or []:
                if _write_annotation(msp, record, y0):
                    annotation_count += 1
        xs = [v for row in geometry for v in (row[0], row[2])]
        zs = [v for row in geometry for v in (row[1], row[3])]
        title = "SECCIÓN TRANSVERSAL %s" % (
            section.get("label") or section.get("number"))
        msp.add_text(
            title,
            dxfattribs={"height": 0.24, "layer": "G-ANNO-TTLB",
                        "color": 256, "lineweight": -1}).set_placement(
            (min(xs), max(zs) + y0 + 0.22))
        diagnostic = (
            f"{section.get('label')}   {section.get('sheet')}   "
            f"{len(geometry)} seg   {len(section.get('fills') or [])} "
            "rellenos")
        msp.add_text(
            diagnostic,
            dxfattribs={"height": 0.12, "layer": "G-ANNO-NPLT",
                        "color": 256, "lineweight": -1}).set_placement(
            (min(xs), y0 - 2.45))
        drawn += 1
    Path(out_dxf).parent.mkdir(parents=True, exist_ok=True)
    doc.saveas(str(out_dxf))
    return {"drawn": drawn, "fills": fill_count,
            "annotations": annotation_count,
            "pattern_failures": pattern_failures,
            "sections": len(sections), "layers": len(layers)}


def _write_annotation(msp, record: dict, y0: float) -> bool:
    """Draw one section-relative annotation record."""
    kind = str(record.get("kind") or "")
    layer = str(record.get("layer") or "G-ANNO-DIMS")
    color = int(record.get("color") or 256)
    if color == 0:
        color = 256
    lineweight = int(record.get("lineweight") or -1)
    if lineweight == -2:
        lineweight = -1
    if kind == "line":
        points = record.get("points") or []
        if len(points) < 4:
            return False
        msp.add_line(
            (float(points[0]), float(points[1]) + y0),
            (float(points[2]), float(points[3]) + y0),
            dxfattribs={"layer": layer, "color": color,
                        "lineweight": lineweight})
        return True
    if kind in ("text", "mtext"):
        position = record.get("position") or []
        if len(position) < 2:
            return False
        height = float(record.get("height") or 0.1)
        rotation = float(record.get("rotation") or 0.0)
        text = str(record.get("text") or "")
        if kind == "text":
            entity = msp.add_text(
                text,
                dxfattribs={"height": height, "rotation": rotation,
                            "layer": layer, "color": color,
                            "lineweight": lineweight})
            entity.set_placement(
                (float(position[0]), float(position[1]) + y0))
            return True
        entity = msp.add_mtext(
            text,
            dxfattribs={"char_height": height, "layer": layer,
                        "color": color, "lineweight": lineweight})
        entity.set_location(
            (float(position[0]), float(position[1]) + y0),
            rotation=rotation,
            attachment_point=int(record.get("attachment") or 1))
        return True
    if kind == "hatch":
        loops = record.get("loops") or []
        if not loops:
            return False
        hatch = msp.add_hatch(
            color=color,
            dxfattribs={"layer": layer, "lineweight": lineweight})
        hatch.set_solid_fill(color=color)
        for loop in loops:
            points = [(float(x), float(z) + y0) for x, z in loop]
            if len(points) >= 3:
                hatch.paths.add_polyline_path(points, is_closed=True)
        return True
    return False

def index_sections(reference_dir: Path, out_path: Path) -> dict:
    """Index every transverse section (SECCIÓN TRANSVERSAL N-N) by number.

    The reference sheets draw each section inside its A-DETL-THIN frame and
    label it with the blocks named "...SECCIÓN TRANSVERSAL N-N".  The full
    geometry of section N is every line and hatch edge inside its frame.
    """
    import re

    import ezdxf

    from epy_dynamo._autonomy import appearance

    layer_table: dict[str, dict] = {}

    def frame_pairs(msp):
        rows = []
        for entity in msp:
            if entity.dxftype() != "LINE":
                continue
            try:
                if str(entity.dxf.layer) != "A-DETL-THIN":
                    continue
                x1 = float(entity.dxf.start.x)
                y1 = float(entity.dxf.start.y)
                x2 = float(entity.dxf.end.x)
                y2 = float(entity.dxf.end.y)
            except Exception:
                continue
            if abs(y2 - y1) < 0.5 and abs(x2 - x1) > 10000.0:
                rows.append((min(x1, x2), max(x1, x2), y1))
        rows.sort(key=lambda row: (row[0], row[1]))
        groups = []
        for a, b, y in rows:
            placed = False
            for group in groups:
                overlap = min(b, group["b"]) - max(a, group["a"])
                width = min(b - a, group["b"] - group["a"])
                if width > 0.0 and overlap >= 0.5 * width:
                    group["a"] = min(group["a"], a)
                    group["b"] = max(group["b"], b)
                    group["ys"].append(y)
                    placed = True
                    break
            if not placed:
                groups.append({"a": a, "b": b, "ys": [y]})
        frames = [(g["a"], g["b"], min(g["ys"]), max(g["ys"]))
                  for g in groups if len(g["ys"]) >= 2]
        return sorted(frames)

    def block_segments(doc, name, off, depth=0):
        segs = []
        blk = doc.blocks.get(name)
        if blk is None or depth > 4:
            return segs
        for child in blk:
            kind = child.dxftype()
            try:
                if kind == "LINE":
                    segs.append([child.dxf.start.x + off[0],
                                 child.dxf.start.y + off[1],
                                 child.dxf.end.x + off[0],
                                 child.dxf.end.y + off[1]])
                elif kind == "HATCH":
                    from ezdxf.entities.boundary_paths import LineEdge
                    for path in child.paths:
                        for edge in path.edges:
                            if isinstance(edge, LineEdge):
                                segs.append([edge.start[0] + off[0],
                                             edge.start[1] + off[1],
                                             edge.end[0] + off[0],
                                             edge.end[1] + off[1]])
                elif kind == "INSERT":
                    sub = child.dxf.insert
                    segs.extend(block_segments(
                        doc, child.dxf.name,
                        (off[0] + float(sub.x), off[1] + float(sub.y)),
                        depth + 1))
            except Exception:
                continue
        return segs

    indexed = []
    seen = set()
    for dxf_path in sorted(Path(reference_dir).rglob("C-30*.dxf")):
        try:
            doc = ezdxf.readfile(str(dxf_path))
        except Exception:
            continue
        msp = doc.modelspace()
        for layer in doc.layers:
            name = str(layer.dxf.name)
            if name not in layer_table:
                layer_table[name] = appearance.layer_style(layer)
        frames = frame_pairs(msp)
        if not frames:
            continue
        grouped = {}
        for entity in msp:
            if entity.dxftype() != "INSERT":
                continue
            match = re.search(r"SECCI[ÓO]N\s+TRANSVERSAL\s+(\d+)-(\d+)",
                              entity.dxf.name or "")
            if not match:
                continue
            number = int(match.group(1))
            off = (float(entity.dxf.insert.x),
                   float(entity.dxf.insert.y))
            grouped.setdefault(number, []).extend(
                block_segments(doc, entity.dxf.name, off))
        taken = set()
        sheet_sections = []
        for number in sorted(grouped):
            if number in seen:
                continue
            segs = grouped[number]
            if not segs:
                continue
            xs = [v for row in segs for v in (row[0], row[2])]
            cx = (min(xs) + max(xs)) / 2.0
            best = None
            best_score = None
            for fi, (a, b, _y0, _y1) in enumerate(frames):
                if fi in taken:
                    continue
                if a <= cx <= b:
                    score = 0.0
                else:
                    score = min(abs(cx - a), abs(cx - b))
                if best_score is None or score < best_score:
                    best_score = score
                    best = fi
            if best is None:
                continue
            taken.add(best)
            xmin, xmax, ymin, ymax = frames[best]
            lines = []
            line_layers = []
            terrain_lines = []
            grid_lines = []
            wide = 0.6 * (xmax - xmin)
            tall = 0.5 * (ymax - ymin)
            for entity in msp:
                if entity.dxftype() != "LINE":
                    continue
                try:
                    layer = str(entity.dxf.layer)
                    x1 = float(entity.dxf.start.x)
                    y1 = float(entity.dxf.start.y)
                    x2 = float(entity.dxf.end.x)
                    y2 = float(entity.dxf.end.y)
                except Exception:
                    continue
                if layer.startswith("G-ANNO"):
                    continue
                is_terrain = layer.startswith("C-TOPO")
                if max(x1, x2) < xmin or min(x1, x2) > xmax:
                    continue
                if max(y1, y2) < ymin or min(y1, y2) > ymax:
                    continue
                if abs(y2 - y1) < 0.5 and abs(x2 - x1) > wide:
                    if (not is_terrain
                            and not (min(y1, y2) - ymin < 20.0
                                     or ymax - max(y1, y2) < 20.0)):
                        grid_lines.append([round(x1, 3), round(y1, 3),
                                           round(x2, 3), round(y2, 3)])
                    continue
                if abs(x2 - x1) < 1.0 and abs(y2 - y1) > tall:
                    if (not is_terrain
                            and not (min(x1, x2) - xmin < 20.0
                                     or xmax - max(x1, x2) < 20.0)):
                        grid_lines.append([round(x1, 3), round(y1, 3),
                                           round(x2, 3), round(y2, 3)])
                    continue
                row = [round(x1, 3), round(y1, 3),
                       round(x2, 3), round(y2, 3)]
                if is_terrain:
                    terrain_lines.append(row)
                else:
                    lines.append(row)
                    line_layers.append(layer)
            import math
            import ezdxf.entities.boundary_paths as bpaths

            def arc_points(edge, count=14):
                cx = float(edge.center[0])
                cy = float(edge.center[1])
                radius = float(edge.radius)
                start = math.radians(float(edge.start_angle))
                end = math.radians(float(edge.end_angle))
                if not edge.ccw:
                    start, end = end, start
                if end < start:
                    end += 2.0 * math.pi
                result = []
                for k in range(count + 1):
                    angle = start + (end - start) * k / count
                    result.append((cx + radius * math.cos(angle),
                                   cy + radius * math.sin(angle)))
                return result

            hatches = []
            terrain_hatches = []
            for entity in msp:
                if entity.dxftype() != "HATCH":
                    continue
                try:
                    layer = str(entity.dxf.layer)
                except Exception:
                    layer = ""
                if layer.startswith("G-ANNO"):
                    continue
                is_terrain = layer.startswith("C-TOPO")
                segments = []
                loops = []
                try:
                    for path in entity.paths:
                        points = []
                        if isinstance(path, bpaths.PolylinePath):
                            for vertex in path.vertices:
                                points.append((float(vertex[0]),
                                               float(vertex[1])))
                        else:
                            for edge in path.edges:
                                if isinstance(edge, bpaths.LineEdge):
                                    a = (float(edge.start[0]),
                                         float(edge.start[1]))
                                    b = (float(edge.end[0]),
                                         float(edge.end[1]))
                                    points.extend([a, b])
                                    segments.append([a[0], a[1], b[0], b[1]])
                                elif isinstance(edge, bpaths.ArcEdge):
                                    arc = arc_points(edge)
                                    points.extend(arc)
                                    for k in range(len(arc) - 1):
                                        segments.append(
                                            [arc[k][0], arc[k][1],
                                             arc[k + 1][0], arc[k + 1][1]])
                        if len(points) >= 3:
                            loops.append(points)
                except Exception:
                    continue
                if not segments:
                    continue
                hx = [v for seg in segments for v in (seg[0], seg[2])]
                hy = [v for seg in segments for v in (seg[1], seg[3])]
                if max(hx) < xmin or min(hx) > xmax:
                    continue
                if max(hy) < ymin or min(hy) > ymax:
                    continue
                try:
                    pattern = str(entity.dxf.pattern_name)
                except Exception:
                    pattern = ""
                solid = pattern.upper() == "SOLID" or entity.pattern is None
                pat_lines = []
                if not solid and entity.pattern is not None:
                    try:
                        for line in entity.pattern.lines:
                            pat_lines.append(line.as_list())
                    except Exception:
                        pat_lines = []
                try:
                    color = int(entity.dxf.color)
                except Exception:
                    color = 7
                if color in (0, 256):
                    try:
                        color = int(msp.doc.layers.get(layer).color)
                    except Exception:
                        color = 7
                try:
                    scale = float(entity.dxf.get("pattern_scale", 1.0))
                except Exception:
                    scale = 1.0
                try:
                    angle = float(entity.dxf.get("pattern_angle", 0.0))
                except Exception:
                    angle = 0.0
                try:
                    lineweight = int(entity.dxf.get("lineweight", -1))
                except Exception:
                    lineweight = -1
                entry = {"pattern": pattern, "solid": solid,
                         "color": color, "segments": segments,
                         "loops": loops, "lines": pat_lines,
                         "layer": layer, "scale": scale,
                         "angle": angle, "lineweight": lineweight}
                if is_terrain:
                    terrain_hatches.append(entry)
                else:
                    hatches.append(entry)
            if len(lines) < 5:
                continue
            # el "parche" (relleno de fondo de area dominante) desaparece
            if hatches:
                hx = [v for h in hatches for seg in h["segments"]
                      for v in (seg[0], seg[2])]
                hz = [v for h in hatches for seg in h["segments"]
                      for v in (seg[1], seg[3])]
                bbox_area = ((max(hx) - min(hx)) * (max(hz) - min(hz))
                             if hx and hz else 0.0)

                def _hatch_area(h):
                    total = 0.0
                    for loop in h.get("loops") or []:
                        pts = np.asarray(loop, float)
                        if len(pts) >= 3:
                            xx = pts[:, 0]
                            zz = pts[:, 1]
                            total += 0.5 * abs(float(np.sum(
                                xx * np.roll(zz, -1) - zz * np.roll(xx, -1))))
                    return total

                if bbox_area > 0:
                    hatches = [h for h in hatches
                               if _hatch_area(h) < 0.5 * bbox_area]
            all_segments = [list(row) for row in lines]
            geometry_styles = list(line_layers)
            for hatch in hatches:
                all_segments.extend(hatch["segments"])
                geometry_styles.extend(["A-DETL-THIN"]
                                       * len(hatch["segments"]))
            while len(geometry_styles) < len(all_segments):
                geometry_styles.append("A-DETL-THIN")
            geometry_styles = geometry_styles[:len(all_segments)]
            zs = [v for row in all_segments for v in (row[1], row[3])]
            hatch_z = [v for hatch in hatches for seg in hatch["segments"]
                       for v in (seg[1], seg[3])]
            zmax = max(hatch_z) if hatch_z else float(np.percentile(zs, 99.5))
            # eje de la lamina: etiqueta de offset 0.00 bajo la seccion.
            import re as _re
            axis_x = None
            for entity in msp:
                if entity.dxftype() not in ("TEXT", "MTEXT"):
                    continue
                try:
                    text = (entity.dxf.text if entity.dxftype() == "TEXT"
                            else entity.text)
                    text = str(text).replace(",", ".")
                    text = _re.sub(r"\{\\[^;]*;", "", text)
                    text = text.replace("}", "").strip()
                    if not _re.match(r"^-?0\.0{1,2}$", text):
                        continue
                    tx = float(entity.dxf.insert.x)
                    ty = float(entity.dxf.insert.y)
                except Exception:
                    continue
                if (xmin - 3000.0 <= tx <= xmax + 3000.0
                        and ymin - 4000.0 <= ty <= ymin + 500.0):
                    axis_x = tx
            if axis_x is None:
                axis_x = 0.5 * (xmin + xmax)
            axis_z = None
            for hatch in hatches:
                for x1, z1, x2, z2 in hatch["segments"]:
                    if min(x1, x2) - 1e-9 <= axis_x <= max(x1, x2) + 1e-9:
                        if abs(x2 - x1) < 1e-9:
                            value = max(z1, z2)
                        else:
                            value = z1 + (axis_x - x1) / (x2 - x1) * (z2 - z1)
                        if axis_z is None or value > axis_z:
                            axis_z = value
            if axis_z is None:
                for x1, z1, x2, z2 in all_segments:
                    if min(x1, x2) - 1e-9 <= axis_x <= max(x1, x2) + 1e-9:
                        if abs(x2 - x1) < 1e-9:
                            value = max(z1, z2)
                        else:
                            value = z1 + (axis_x - x1) / (x2 - x1) * (z2 - z1)
                        if axis_z is None or value > axis_z:
                            axis_z = value
            if axis_z is None:
                axis_z = zmax
            xc = axis_x
            zmax = axis_z
            geometry = [[round((row[0] - xc) / 1000.0, 4),
                         round((row[1] - zmax) / 1000.0, 4),
                         round((row[2] - xc) / 1000.0, 4),
                         round((row[3] - zmax) / 1000.0, 4)]
                        for row in all_segments]
            line_geometry = [[round((row[0] - xc) / 1000.0, 4),
                              round((row[1] - zmax) / 1000.0, 4),
                              round((row[2] - xc) / 1000.0, 4),
                              round((row[3] - zmax) / 1000.0, 4)]
                             for row in lines]
            grid = [[round((row[0] - xc) / 1000.0, 4),
                     round((row[1] - zmax) / 1000.0, 4),
                     round((row[2] - xc) / 1000.0, 4),
                     round((row[3] - zmax) / 1000.0, 4)]
                    for row in grid_lines]
            patterns = sorted({h["pattern"] for h in hatches if h["pattern"]})
            fills = []
            for hatch in hatches:
                transformed_loops = []
                for loop in hatch["loops"]:
                    points = [[round((x - xc) / 1000.0, 4),
                               round((z - zmax) / 1000.0, 4)]
                              for x, z in loop]
                    if len(points) >= 3:
                        transformed_loops.append(points)
                if not transformed_loops:
                    continue
                transformed_lines = []
                for line in hatch["lines"]:
                    base = line[1]
                    offset = line[2]
                    transformed_lines.append([
                        float(line[0]),
                        [round((float(base[0]) - xc) / 1000.0, 5),
                         round((float(base[1]) - zmax) / 1000.0, 5)],
                        [round(float(offset[0]) / 1000.0, 5),
                         round(float(offset[1]) / 1000.0, 5)],
                        [round(float(d) / 1000.0, 5) for d in line[3]],
                    ])
                fills.append({"pattern": hatch["pattern"],
                              "solid": hatch["solid"],
                              "color": hatch["color"],
                              "loops": transformed_loops,
                              "lines": transformed_lines,
                              "layer": hatch["layer"],
                              "scale": hatch["scale"],
                              "angle": hatch["angle"],
                              "lineweight": hatch["lineweight"]})
            seen.add(number)
            terrain_geometry = [
                [round((row[0] - xc) / 1000.0, 4),
                 round((row[1] - zmax) / 1000.0, 4),
                 round((row[2] - xc) / 1000.0, 4),
                 round((row[3] - zmax) / 1000.0, 4)]
                for row in terrain_lines]
            terrain_fills = []
            for hatch in terrain_hatches:
                loops_t = []
                for loop in hatch["loops"]:
                    pts = [[round((x - xc) / 1000.0, 4),
                            round((z - zmax) / 1000.0, 4)]
                           for x, z in loop]
                    if len(pts) >= 3:
                        loops_t.append(pts)
                if loops_t:
                    lines_t = []
                    for line in hatch["lines"]:
                        base = line[1]
                        offset = line[2]
                        lines_t.append([
                            float(line[0]),
                            [round((float(base[0]) - xc) / 1000.0, 5),
                             round((float(base[1]) - zmax) / 1000.0, 5)],
                            [round(float(offset[0]) / 1000.0, 5),
                             round(float(offset[1]) / 1000.0, 5)],
                            [round(float(d) / 1000.0, 5) for d in line[3]],
                        ])
                    terrain_fills.append({"pattern": hatch["pattern"],
                                          "solid": hatch["solid"],
                                          "color": hatch["color"],
                                          "loops": loops_t,
                                          "layer": hatch["layer"],
                                          "scale": hatch["scale"],
                                          "angle": hatch["angle"],
                                          "lineweight": hatch["lineweight"],
                                          "lines": lines_t})
            sheet_sections.append({
                "number": number,
                "label": "%d-%d" % (number, number),
                "sheet": dxf_path.stem,
                "frame": [round(xmin, 1), round(xmax, 1),
                          round(ymin, 1), round(ymax, 1)],
                "anchor": [round(xc, 3), round(zmax, 3)],
                "lines": len(lines),
                "hatches": len(hatches),
                "patterns": patterns,
                "geometry": geometry,
                "line_geometry": line_geometry,
                "grid": grid,
                "terrain": {"lines": [], "fills": []},
                "geometry_styles": geometry_styles,
                "fills": fills,
                "annotations": [],
            })
        annotations = appearance.collect_annotations(msp, sheet_sections)
        for section in sheet_sections:
            section["annotations"] = annotations.get(section["number"], [])
        indexed.extend(sheet_sections)
    indexed.sort(key=lambda item: item["number"])
    nums = [item["number"] for item in indexed]
    gaps = [n for n in range(1, (max(nums) if nums else 0) + 1)
            if n not in nums]
    payload = {"count": len(indexed), "numbers": nums, "gaps": gaps,
               "layers": appearance.finalize_layer_table(layer_table),
               "sections": indexed}
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    Path(out_path).write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                              encoding="utf-8")
    return {"count": len(indexed), "numbers": nums, "gaps": gaps}

def write_index_dxf(index_path: Path, out_dxf: Path,
                    spacing: float = 3.0, text_height: float = 120.0) -> dict:
    """Draw the indexed sections (millimeters) with legible labels.

    The sections are stored in meters; the sheet is written in millimeters
    so the labels and dimensions match the reference drawings (mm).
    """
    import ezdxf

    payload = json.loads(Path(index_path).read_text(encoding="utf-8-sig"))
    sections = payload.get("sections", [])
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 4
    doc.layers.add("SECCION", color=7)
    doc.layers.add("COTAS", color=3)
    doc.layers.add("TEXT", color=2)
    msp = doc.modelspace()
    scale = 1000.0
    cursor = 0.0
    drawn = 0
    for section in sections:
        geometry = section.get("geometry") or []
        if len(geometry) < 5:
            continue
        xs = [v for row in geometry for v in (row[0], row[2])]
        zs = [v for row in geometry for v in (row[1], row[3])]
        lo = min(xs) * scale
        hi = max(xs) * scale
        z_lo = min(zs) * scale
        z_hi = max(zs) * scale
        width = hi - lo
        height = z_hi - z_lo
        x0 = cursor - lo
        for x1, z1, x2, z2 in geometry:
            msp.add_line((float(x1) * scale + x0, float(z1) * scale),
                         (float(x2) * scale + x0, float(z2) * scale),
                         dxfattribs={"layer": "SECCION"})
        msp.add_text(
            "%s   %s   ancho %.2f m   alto %.2f m   %d seg" % (
                section.get("label"), section.get("sheet"),
                width / scale, height / scale, len(geometry)),
            dxfattribs={"height": text_height, "layer": "TEXT"}).set_placement(
            (cursor, z_lo - 2.5 * text_height))
        msp.add_line((cursor, z_lo - 0.6 * text_height),
                     (cursor + width, z_lo - 0.6 * text_height),
                     dxfattribs={"layer": "COTAS"})
        msp.add_text("%.2f" % (width / scale),
                     dxfattribs={"height": text_height * 0.8,
                                 "layer": "COTAS"}).set_placement(
            (cursor + width * 0.5, z_lo - 1.9 * text_height))
        cursor += width + spacing * scale
        drawn += 1
    Path(out_dxf).parent.mkdir(parents=True, exist_ok=True)
    doc.saveas(str(out_dxf))
    return {"drawn": drawn}

def translate_model(axis_path: Path, index_path: Path, mesh_path: Path,
                    out_path: Path, step: float = 0.02) -> dict:
    """Translate the model into the four native Civil 3D inputs.

    alignment : centerline polyline + stations (native Alignment)
    profile   : elevation along the centerline (native Profile)
    assembly  : one cross-section template per section number (native
                Subassembly, created from the polyline in Civil)
    surface   : topography layer of the exported mesh (native Surface)
    """
    axis_doc = json.loads(Path(axis_path).read_text(encoding="utf-8-sig"))
    points = axis_doc.get("points") or []
    if len(points) < 2:
        raise ValueError("axis has fewer than two points")
    stations = [0.0]
    for i in range(1, len(points)):
        dx = float(points[i][0]) - float(points[i - 1][0])
        dy = float(points[i][1]) - float(points[i - 1][1])
        stations.append(stations[-1] + float(np.hypot(dx, dy)))
    alignment = {
        "points": [[round(float(p[0]), 4), round(float(p[1]), 4)]
                   for p in points],
        "stations": [round(s, 4) for s in stations],
        "length": round(stations[-1], 4),
    }
    profile = {
        "stations": [round(s, 4) for s in stations],
        "elevations": [round(float(p[2]), 4) for p in points],
        "z_min": round(min(float(p[2]) for p in points), 4),
        "z_max": round(max(float(p[2]) for p in points), 4),
    }
    index_doc = json.loads(Path(index_path).read_text(encoding="utf-8-sig"))
    assemblies = []
    for section in index_doc.get("sections", []):
        geometry = section.get("geometry") or []
        if len(geometry) < 5:
            continue
        xs = [v for row in geometry for v in (row[0], row[2])]
        lo, hi = min(xs), max(xs)
        offsets = np.arange(lo, hi + step * 0.5, step)

        def envelope(segments):
            values = np.full(offsets.shape, np.nan)
            for i, offset in enumerate(offsets):
                found = []
                for x1, z1, x2, z2 in segments:
                    if min(x1, x2) <= offset <= max(x1, x2):
                        if abs(x2 - x1) < 1e-9:
                            found.append(max(z1, z2))
                        else:
                            ratio = (offset - x1) / (x2 - x1)
                            found.append(z1 + ratio * (z2 - z1))
                if found:
                    values[i] = max(found)
            return values

        # El ensamblaje nativo de la cota superior es la linea de
        # referencia (las esquinas reales); los rellenos completan los
        # bordes que no son linea (p. ej. acera exterior).
        segments = [tuple(float(v) for v in row) for row in geometry]
        elevations = envelope(segments)
        finite = np.isfinite(elevations)
        if finite.any():
            limit = float(np.nanmax(elevations)) - 0.8
            finite = finite & (elevations >= limit)
            if finite.any():
                first = int(np.flatnonzero(finite)[0])
                last = int(np.flatnonzero(finite)[-1]) + 1
                offsets = offsets[first:last]
                elevations = elevations[first:last]
        offsets, elevations = _clean_top_line(offsets, elevations)
        vertex_xs = sorted({round(float(value), 3) for row in geometry
                            for value in (row[0], row[2])})
        extras = []
        finite_env = np.isfinite(elevations)
        if finite_env.sum() >= 2:
            for vertex in vertex_xs:
                if vertex < offsets[0] or vertex > offsets[-1]:
                    continue
                value = float(np.interp(vertex, offsets[finite_env],
                                        elevations[finite_env]))
                if np.isfinite(value):
                    extras.append((vertex, value))
        if extras:
            all_x = np.r_[offsets, [item[0] for item in extras]]
            all_z = np.r_[elevations, [item[1] for item in extras]]
            order = np.argsort(all_x, kind="stable")
            all_x = all_x[order]
            all_z = all_z[order]
            unique_x = [all_x[0]]
            unique_z = [all_z[0]]
            for xv, zv in zip(all_x[1:], all_z[1:]):
                if abs(xv - unique_x[-1]) < 1e-6:
                    if np.isfinite(zv) and (not np.isfinite(unique_z[-1])
                                            or zv > unique_z[-1]):
                        unique_z[-1] = zv
                else:
                    unique_x.append(xv)
                    unique_z.append(zv)
            offsets = np.asarray(unique_x, float)
            elevations = np.asarray(unique_z, float)
        keep = np.isfinite(elevations)
        if keep.sum() >= 5:
            band = elevations[keep]
            limit = float(np.max(band)) - 0.8
            keep &= elevations >= limit
            inside = np.flatnonzero(keep)
            keep = np.zeros_like(keep)
            if inside.size:
                span = slice(int(inside[0]), int(inside[-1]) + 1)
                keep[span] = np.isfinite(elevations[span])
        if keep.sum() < 5:
            keep = np.isfinite(elevations)
        if keep.sum() < 5:
            continue
        offsets_kept = offsets[keep]
        elevations_kept = elevations[keep]
        assemblies.append({
            "number": section["number"],
            "label": section.get("label"),
            "sheet": section.get("sheet"),
            "offsets": [round(float(v), 4) for v in offsets_kept],
            "elevations": [round(float(v), 4) for v in elevations_kept],
            "width": round(float(hi - lo), 2),
        })
    surface = {"source": str(Path(mesh_path)), "layer": "C-TOPO-____-OTLN"}
    payload = {
        "method": "revit->civil native",
        "alignment": alignment,
        "profile": profile,
        "assemblies": assemblies,
        "surface": surface,
        "counts": {"alignment_points": len(alignment["points"]),
                   "assemblies": len(assemblies),
                   "stations": len(stations)},
    }
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    Path(out_path).write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                              encoding="utf-8")
    return payload["counts"]

def write_corridor_request(native_path: Path, out_json: Path,
                           alignment_name: str = "Eje_Paseo",
                           profile_name: str = "Rasante_Paseo",
                           max_sections: int = 0,
                           index_path: Path | None = None) -> dict:
    """Emit the EPYCORRIDOR request that builds native Civil corridors.

    If ``index_path`` is given, each section also carries its material
    polygons (the fills) so Civil builds the corridor with the material
    shapes, not only the silhouette.
    """
    payload = json.loads(Path(native_path).read_text(encoding="utf-8-sig"))
    alignment = payload.get("alignment") or {}
    profile = payload.get("profile") or {}
    assemblies = payload.get("assemblies") or []
    material_fills: dict[int, list] = {}
    if index_path is not None and Path(index_path).exists():
        index_doc = json.loads(
            Path(index_path).read_text(encoding="utf-8-sig"))
        for item in index_doc.get("sections", []):
            fills = []
            for fill in item.get("fills") or []:
                loops = fill.get("loops") or []
                if not loops:
                    continue
                outer = max(loops, key=len)
                if len(outer) >= 3:
                    fills.append({
                        "Pattern": fill.get("pattern") or "SOLID",
                        "Points": [[round(float(px), 4), round(float(pz), 4)]
                                   for px, pz in outer],
                    })
            material_fills[int(item.get("number"))] = fills
    sections = []
    for item in assemblies:
        number = item.get("number")
        sections.append({
            "Number": number,
            "Label": item.get("label") or str(number),
            "Offsets": item.get("offsets") or [],
            "Elevations": item.get("elevations") or [],
            "Materials": material_fills.get(int(number), [])
            if number is not None else [],
        })
    request = {
        "OutDir": str(Path(out_json).parent),
        "Report": "corridor.report.json",
        "AlignmentName": alignment_name,
        "Axis": alignment.get("points") or [],
        "ProfileName": profile_name,
        "Stations": profile.get("stations") or [],
        "Elevations": profile.get("elevations") or [],
        "Sections": sections,
        "MaxSections": max_sections,
    }
    Path(out_json).parent.mkdir(parents=True, exist_ok=True)
    Path(out_json).write_text(json.dumps(request, ensure_ascii=False, indent=1),
                              encoding="utf-8")
    return {"sections": len(sections), "axis_points": len(request["Axis"])}

def _corridor_offsets(links, axis_points):
    """Convert corridor link endpoints to (offset, z) pairs at station 0."""
    from epy_dynamo._autonomy import process

    points = np.asarray(axis_points, float)
    cumulative = np.r_[0.0, np.cumsum(
        np.linalg.norm(np.diff(points[:, :2], axis=0), axis=1))]
    base, tangent, normal = process.station_frame(points, cumulative, 0.0)
    segments = []
    for x1, y1, z1, x2, y2, z2 in np.asarray(links, float):
        o1 = (x1 - base[0]) * normal[0] + (y1 - base[1]) * normal[1]
        o2 = (x2 - base[0]) * normal[0] + (y2 - base[1]) * normal[1]
        segments.append((o1, z1, o2, z2))
    return segments


def _top_on_grid(segments, grid):
    values = np.full(grid.shape, np.nan)
    for index, offset in enumerate(grid):
        candidates = []
        for x1, z1, x2, z2 in segments:
            if min(x1, x2) - 1e-9 <= offset <= max(x1, x2) + 1e-9:
                if abs(x2 - x1) < 1e-9:
                    candidates.append(max(z1, z2))
                else:
                    ratio = (offset - x1) / (x2 - x1)
                    candidates.append(z1 + ratio * (z2 - z1))
        if candidates:
            values[index] = max(candidates)
    return values


def top_line_diagnostic(corridor_path: Path, index_path: Path,
                        axis_path: Path, out_path: Path,
                        numbers=None, tol: float = 0.001) -> dict:
    """Quantify the top-surface line: crown, steps (curb/vado) and error."""
    corridor = json.loads(Path(corridor_path).read_text(encoding="utf-8-sig"))
    index = json.loads(Path(index_path).read_text(encoding="utf-8-sig"))
    sections = {item["number"]: item for item in index["sections"]}
    axis = json.loads(Path(axis_path).read_text(encoding="utf-8-sig"))
    selected = set(numbers) if numbers else None
    rows = []
    for entry in corridor.get("corridors", []):
        number = int(entry["corridor"].split("_")[1])
        if selected is not None and number not in selected:
            continue
        if number not in sections:
            continue
        links_c = entry.get("links") or []
        names_c = entry.get("link_names") or []
        if names_c and len(names_c) == len(links_c):
            links_c = [row for row, name in zip(links_c, names_c)
                       if not str(name).startswith("MAT_")]
        segments_c = _corridor_offsets(links_c, axis["points"])
        geometry = np.asarray(sections[number]["geometry"], float)
        segments_r = [(r[0], r[1], r[2], r[3]) for r in geometry]
        c_lo = min(min(s[0], s[2]) for s in segments_c)
        c_hi = max(max(s[0], s[2]) for s in segments_c)
        r_lo = min(min(s[0], s[2]) for s in segments_r)
        r_hi = max(max(s[0], s[2]) for s in segments_r)
        lo = max(c_lo, r_lo)
        hi = min(c_hi, r_hi)
        if hi - lo < 5:
            continue
        grid = np.arange(r_lo, r_hi, 0.02)
        zc = _top_on_grid(segments_c, grid)
        zr = _top_on_grid(segments_r, grid)
        _, zc = _clean_top_line(grid, zc)
        _, zr = _clean_top_line(grid, zr)
        mask = np.isfinite(zc) & np.isfinite(zr)
        if mask.sum() < 20:
            continue
        zero_c = float(np.interp(0.0, grid[mask], zc[mask]))
        zero_r = float(np.interp(0.0, grid[mask], zr[mask]))
        a = zc - zero_c
        b = zr - zero_r
        error = np.abs(a - b)
        planter_labels = [
            float(ann["position"][0])
            for ann in sections[number].get("annotations") or []
            if ann.get("kind") in ("mtext", "text")
            and "JARDINERA" in str(ann.get("text", "")).upper()
        ]
        planter_bands = [(x - 1.5, x + 1.5) for x in planter_labels]

        def _is_planter(offset):
            return any(lo <= offset <= hi for lo, hi in planter_bands)

        steps = []
        for source, values, name in ((zc, a, "corridor"),
                                     (zr, b, "reference")):
            delta = np.diff(values[mask])
            jump_index = np.flatnonzero(np.abs(delta) > 0.05)
            for item in jump_index:
                offset = float(grid[mask][item])
                steps.append({
                    "line": name,
                    "offset": round(offset, 3),
                    "step_m": round(float(delta[item]), 3),
                    "jardinera": _is_planter(offset),
                })
        score = float(np.mean(error[mask] <= tol))
        center = np.abs(grid[mask]) <= 1.0
        if center.any():
            zc_center = np.where(center, zc[mask], -np.inf)
            zr_center = np.where(center, zr[mask], -np.inf)
            crown_offsets = [
                round(float(grid[mask][np.argmax(zc_center)]), 3),
                round(float(grid[mask][np.argmax(zr_center)]), 3),
            ]
        else:
            crown_offsets = [0.0, 0.0]
        rows.append({
            "number": number,
            "label": sections[number]["label"],
            "crown_offset": crown_offsets,
            "max_error_m": round(float(np.nanmax(error[mask])), 3),
            "max_error_offset": round(float(grid[mask][np.argmax(error[mask])]), 3),
            "within_1mm": round(score, 4),
            "steps": steps,
            "steps_rodamiento": sum(1 for item in steps
                                    if not item["jardinera"]),
            "steps_jardinera": sum(1 for item in steps
                                   if item["jardinera"]),
        })
    rows.sort(key=lambda row: row["number"])
    payload = {"count": len(rows), "sections": rows}
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    Path(out_path).write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                              encoding="utf-8")
    return payload


def render_sections_png(corridor_path: Path, index_path: Path,
                        axis_path: Path, out_dir: Path, numbers=None,
                        dpi: int = 180, tol: float = 0.01) -> dict:
    """Render overlay PNGs (reference vs corridor top line) per section."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    corridor = json.loads(Path(corridor_path).read_text(encoding="utf-8-sig"))
    index = json.loads(Path(index_path).read_text(encoding="utf-8-sig"))
    sections = {item["number"]: item for item in index["sections"]}
    axis = json.loads(Path(axis_path).read_text(encoding="utf-8-sig"))
    selected = list(numbers) if numbers else sorted(sections)
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    drawn = []
    for entry in corridor.get("corridors", []):
        number = int(entry["corridor"].split("_")[1])
        if number not in selected or number not in sections:
            continue
        segments_c = _corridor_offsets(entry.get("links") or [],
                                       axis["points"])
        geometry = np.asarray(sections[number]["geometry"], float)
        segments_r = [(r[0], r[1], r[2], r[3]) for r in geometry]
        c_lo = min(min(s[0], s[2]) for s in segments_c)
        c_hi = max(max(s[0], s[2]) for s in segments_c)
        r_lo = min(min(s[0], s[2]) for s in segments_r)
        r_hi = max(max(s[0], s[2]) for s in segments_r)
        lo = max(c_lo, r_lo)
        hi = min(c_hi, r_hi)
        if hi - lo < 2:
            continue
        grid = np.arange(lo, hi, 0.02)
        zc = _top_on_grid(segments_c, grid)
        zr = _top_on_grid(segments_r, grid)
        _, zc = _clean_top_line(grid, zc)
        _, zr = _clean_top_line(grid, zr)
        mask = np.isfinite(zc) & np.isfinite(zr)
        if mask.sum() < 20:
            continue
        top_c = zc - float(np.interp(0.0, grid[mask], zc[mask]))
        top_r = zr - float(np.interp(0.0, grid[mask], zr[mask]))
        error = np.abs(top_c - top_r)
        score = 100.0 * float(np.mean(error[mask] <= tol))
        fig, (ax_top, ax_full) = plt.subplots(
            2, 1, figsize=(13, 7.5),
            gridspec_kw={"height_ratios": [1.15, 1.0]}, dpi=dpi)
        ax_top.axhline(0.0, color="#dddddd", linewidth=0.6)
        ax_top.plot(grid[mask], top_r[mask], color="#e07b00", linewidth=2.4,
                    label="referencia (linea superior)")
        ax_top.plot(grid[mask], top_c[mask], color="#c00000", linewidth=1.6,
                    linestyle=(0, (4, 2)), label="corredor Civil")
        worst = int(np.argmax(error[mask]))
        ax_top.annotate("max %.0f mm @ %.2f m" % (
            error[mask][worst] * 1000.0, grid[mask][worst]),
            xy=(grid[mask][worst], top_c[mask][worst]),
            xytext=(5, 18), textcoords="offset points", fontsize=8,
            color="#c00000",
            arrowprops={"arrowstyle": "->", "color": "#c00000", "lw": 0.8})
        ax_top.set_title("%s  (%s)  |  coincidencia <=2 cm: %.1f %%  |  "
                         "max %.0f mm" % (
                             sections[number]["label"],
                             sections[number]["sheet"], score,
                             error[mask].max() * 1000.0), fontsize=10)
        ax_top.set_ylabel("cota relativa (m)")
        ax_top.grid(True, alpha=0.25, linewidth=0.5)
        ax_top.legend(fontsize=8, loc="lower left")
        for x1, z1, x2, z2 in segments_r:
            ax_full.plot([x1, x2], [z1 - np.nanmax(zr[mask]),
                                    z2 - np.nanmax(zr[mask])],
                         color="#999999", linewidth=0.5)
        for x1, z1, x2, z2 in segments_c:
            ax_full.plot([x1, x2], [z1 - np.nanmax(zc[mask]),
                                    z2 - np.nanmax(zc[mask])],
                         color="#2f6fb3", linewidth=0.5, alpha=0.8)
        ax_full.set_title("seccion completa: referencia (gris) vs corredor (azul)",
                          fontsize=9)
        ax_full.set_xlabel("offset (m)")
        ax_full.set_ylabel("cota relativa (m)")
        ax_full.grid(True, alpha=0.25, linewidth=0.5)
        ax_full.set_xlim(lo - 0.5, hi + 0.5)
        fig.tight_layout()
        path = Path(out_dir) / ("seccion_%02d.png" % number)
        fig.savefig(str(path))
        plt.close(fig)
        drawn.append(str(path))
    return {"drawn": drawn, "count": len(drawn)}

def _clean_top_line(offsets, values, min_depth: float = 0.03,
                    max_width: float = 0.35, vertical: float = 1.0,
                    min_end_drop: float = 0.03):
    """Remove end faces and narrow curb remates from a top line."""
    x = np.asarray(offsets, float)
    z = np.asarray(values, float)
    n = x.size
    if n < 5:
        return x, z.copy()
    keep = np.isfinite(z)

    def slope(i, j):
        dx = x[i] - x[j]
        return abs((z[i] - z[j]) / dx) if abs(dx) > 1e-9 else np.inf

    for i in range(n - 2, 0, -1):
        if not (keep[i] and keep[i + 1]):
            continue
        dz = z[i + 1] - z[i]
        if (dz <= -min_end_drop and slope(i + 1, i) > vertical
                and (x[n - 1] - x[i]) <= 0.8):
            keep[i + 1:] = False
            break
    for i in range(1, n - 1):
        if not (keep[i] and keep[i - 1]):
            continue
        dz = z[i] - z[i - 1]
        if (dz >= min_end_drop and slope(i, i - 1) > vertical
                and (x[i] - x[0]) <= 0.8):
            keep[:i] = False
            break
    idx = np.flatnonzero(keep)
    remove = []
    lift = 0.5 * min_depth
    for k in range(1, len(idx) - 1):
        i = idx[k]
        left = None
        right = None
        for j in range(k - 1, -1, -1):
            if z[idx[j]] >= z[i] + lift:
                left = idx[j]
                break
        for j in range(k + 1, len(idx)):
            if z[idx[j]] >= z[i] + lift:
                right = idx[j]
                break
        if left is None or right is None:
            continue
        if (x[right] - x[left]) > max_width:
            continue
        if (min(z[left], z[right]) - z[i]) >= min_depth:
            remove.append(i)
    for position in remove:
        keep[position] = False
    idx = np.flatnonzero(keep)
    # picos estrechos (remates de bordillo): alinearlos a la superficie
    remove_peak = []
    for k in range(1, len(idx) - 1):
        i = idx[k]
        left = None
        right = None
        for j in range(k - 1, -1, -1):
            if z[idx[j]] <= z[i] - lift:
                left = idx[j]
                break
        for j in range(k + 1, len(idx)):
            if z[idx[j]] <= z[i] - lift:
                right = idx[j]
                break
        if left is None or right is None:
            continue
        if (x[right] - x[left]) > max_width:
            continue
        if (z[i] - max(z[left], z[right])) >= min_depth:
            remove_peak.append(i)
    for position in remove_peak:
        keep[position] = False
    if keep.sum() < 5:
        return x, np.where(keep, z, np.nan)
    xk = x[keep]
    zk = z[keep]
    cleaned = np.interp(x, xk, zk)
    cleaned[x < xk[0]] = np.nan
    cleaned[x > xk[-1]] = np.nan
    return x, cleaned


def surface_segments(geometry, step: float = 0.05,
                     tol: float = 0.0015) -> list:
    """Upper envelope of a section geometry as a clean surface polyline.

    Returns consecutive ``[x1, z1, x2, z2]`` segments (section meters) of the
    top surface, collinear points removed.  This is the optional topography
    surface line: it shows where the levels reach instead of the Civil TIN
    triangle wireframe.
    """
    grid = np.asarray(geometry, float)
    if grid.ndim != 2 or len(grid) < 5:
        return []
    xs = np.r_[grid[:, 0], grid[:, 2]]
    lo, hi = float(xs.min()), float(xs.max())
    if hi - lo < 1e-6:
        return []
    samples = np.arange(lo, hi + step * 0.5, step)
    envelope = np.full(samples.shape, np.nan)
    for x1, z1, x2, z2 in grid:
        if abs(x2 - x1) < 1e-9:
            continue
        if x1 < x2:
            a, za, b, zb = x1, z1, x2, z2
        else:
            a, za, b, zb = x2, z2, x1, z1
        mask = (samples >= a - 1e-9) & (samples <= b + 1e-9)
        if not mask.any():
            continue
        values = za + (samples[mask] - a) / (b - a) * (zb - za)
        envelope[mask] = np.fmax(envelope[mask], values)
    finite = np.isfinite(envelope)
    if finite.sum() < 2:
        return []
    idx = np.flatnonzero(finite)
    runs = []
    start = previous = int(idx[0])
    for value in idx[1:]:
        value = int(value)
        if value == previous + 1:
            previous = value
            continue
        runs.append((start, previous))
        start = previous = value
    runs.append((start, previous))
    first, last = max(runs, key=lambda run: run[1] - run[0])
    px = samples[first:last + 1]
    pz = envelope[first:last + 1]
    if px.size < 2:
        return []
    keep = np.zeros(px.size, dtype=bool)
    keep[0] = keep[-1] = True
    stack = [(0, px.size - 1)]
    while stack:
        i, j = stack.pop()
        if j <= i + 1:
            continue
        ax, az = px[i], pz[i]
        bx, bz = px[j], pz[j]
        dx, dz = bx - ax, bz - az
        norm = float(np.hypot(dx, dz))
        if norm < 1e-12:
            distance = np.hypot(px[i + 1:j] - ax, pz[i + 1:j] - az)
        else:
            distance = np.abs(dx * (pz[i + 1:j] - az)
                              - dz * (px[i + 1:j] - ax)) / norm
        if distance.size == 0:
            continue
        offset = int(np.argmax(distance))
        if float(distance[offset]) > tol:
            middle = i + 1 + offset
            keep[middle] = True
            stack.append((i, middle))
            stack.append((middle, j))
    xs_keep = px[keep]
    zs_keep = pz[keep]
    rows = []
    for a, za, b, zb in zip(xs_keep[:-1], zs_keep[:-1],
                            xs_keep[1:], zs_keep[1:]):
        if abs(b - a) < 1e-9:
            continue
        rows.append([round(float(a), 4), round(float(za), 4),
                     round(float(b), 4), round(float(zb), 4)])
    return rows


def apply_surface(index_path: Path, step: float = 0.05) -> dict:
    """Inject the topography surface line into an indexed sections file.

    Each section gets the upper envelope of its own geometry as a single
    clean surface polyline (``terrain.lines``), no triangles and no fills.
    """
    payload = json.loads(Path(index_path).read_text(encoding="utf-8-sig"))
    segments = 0
    sections = 0
    for section in payload.get("sections") or []:
        rows = surface_segments(section.get("geometry") or [], step=step)
        section["terrain"] = {"lines": rows, "fills": [],
                              "surface": True}
        segments += len(rows)
        sections += 1 if rows else 0
    Path(index_path).write_text(
        json.dumps(payload, ensure_ascii=False, indent=1),
        encoding="utf-8")
    return {"sections": sections, "segments": segments}


def structure_coverage(index_path: Path, reference_dir: Path,
                       tolerance: float = 0.001, step: float = 0.02) -> dict:
    """Fraction of each reference section's structural lines reproduced.

    The generated sections are a faithful translation of the reference, so the
    coverage should reach 100 % even at sub-millimetre tolerances.
    """
    import ezdxf

    payload = json.loads(Path(index_path).read_text(encoding="utf-8-sig"))
    sections = payload.get("sections", [])
    cache = {}
    rows = []

    def modelspace(sheet):
        if sheet not in cache:
            try:
                cache[sheet] = ezdxf.readfile(
                    str(Path(reference_dir) / (sheet + ".dxf"))).modelspace()
            except Exception:
                cache[sheet] = None
        return cache[sheet]

    def ref_segments(section):
        frame = section["frame"]
        msp = modelspace(section["sheet"])
        segs = []
        if msp is None:
            return None
        for entity in msp:
            if entity.dxftype() != "LINE":
                continue
            try:
                layer = str(entity.dxf.layer)
                if (layer.startswith("G-ANNO")
                        or layer.startswith("C-TOPO")
                        or layer.startswith("A-FLOR")):
                    continue
                x1 = float(entity.dxf.start.x)
                y1 = float(entity.dxf.start.y)
                x2 = float(entity.dxf.end.x)
                y2 = float(entity.dxf.end.y)
            except Exception:
                continue
            if max(x1, x2) < frame[0] or min(x1, x2) > frame[1]:
                continue
            if max(y1, y2) < frame[2] or min(y1, y2) > frame[3]:
                continue
            if abs(y2 - y1) < 0.5 and abs(x2 - x1) > 10000.0:
                continue
            if abs(x2 - x1) < 1.0 and abs(y2 - y1) > 1500.0:
                continue
            segs.append((x1, y1, x2, y2))
        return np.asarray(segs, float)

    for section in sections:
        anchor = section.get("anchor")
        if not anchor:
            continue
        source = ref_segments(section)
        if source is None or len(source) == 0:
            continue
        xc, zmax = float(anchor[0]), float(anchor[1])
        source[:, [0, 2]] = (source[:, [0, 2]] - xc) / 1000.0
        source[:, [1, 3]] = (source[:, [1, 3]] - zmax) / 1000.0
        target = np.asarray(section["geometry"], float)
        if len(target) == 0:
            continue
        samples = []
        for x1, z1, x2, z2 in source:
            length = float(np.hypot(x2 - x1, z2 - z1))
            count = max(2, int(length / step))
            for k in range(count + 1):
                t = k / count
                samples.append((x1 + t * (x2 - x1), z1 + t * (z2 - z1)))
        ax1 = target[:, 0]
        az1 = target[:, 1]
        ax2 = target[:, 2]
        az2 = target[:, 3]
        dx = ax2 - ax1
        dz = az2 - az1
        l2 = np.maximum(dx * dx + dz * dz, 1e-12)
        hits = 0
        for px, pz in samples:
            t = np.clip(((px - ax1) * dx + (pz - az1) * dz) / l2, 0.0, 1.0)
            distances = np.hypot(px - (ax1 + t * dx), pz - (az1 + t * dz))
            if float(np.min(distances)) <= tolerance:
                hits += 1
        rows.append({"number": section["number"],
                     "label": section.get("label"),
                     "coverage": round(hits / len(samples), 6),
                     "points": len(samples)})
    values = [row["coverage"] for row in rows]
    return {"tolerance_mm": round(tolerance * 1000.0, 3),
            "count": len(rows),
            "sections": rows,
            "mean": round(float(np.mean(values)), 6) if values else 0.0,
            "min": round(float(np.min(values)), 6) if values else 0.0,
            "exact": bool(values and np.min(values) >= 0.999)}
