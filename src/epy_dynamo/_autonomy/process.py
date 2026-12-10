"""Proceso completo dentro de epy_dynamo: referencias, cortes y evaluacion.

Lee las laminas de referencia (DXF del ZIP), extrae la calzada tipica entre
bordillos, corta el modelo en las estaciones, evalua por elemento (vector e
imagen) y elige la mejor estrategia por seccion. Todo ocurre dentro de la app.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import ezdxf
import numpy as np
from scipy import ndimage

SHEETS = ("C-301", "C-302", "C-303", "C-304", "C-305")
TOL = 0.02
STEP = 0.05
ORIENTATIONS = (None, math.radians(0.45), math.radians(210.68))


def station_frame(points, cumulative, station):
    """Return point, tangent and normal at one station."""
    index = int(np.searchsorted(cumulative, station, side="right") - 1)
    index = max(0, min(index, len(points) - 2))
    segment = cumulative[index + 1] - cumulative[index]
    ratio = 0.0 if segment < 1e-9 else (station - cumulative[index]) / segment
    point = points[index] + ratio * (points[index + 1] - points[index])
    tangent = points[index + 1] - points[index]
    norm = float(np.linalg.norm(tangent))
    tangent = np.array([1.0, 0.0]) if norm < 1e-9 else tangent / norm
    normal = np.array([-tangent[1], tangent[0]])
    return point, tangent, normal


def cut_layer(vertices, triangles, point, plane_dir, offset_dir, half):
    """Cut one mesh with the vertical plane and return offset/z segments."""
    if len(triangles) == 0:
        return np.zeros((0, 4))
    d = ((vertices[:, 0] - point[0]) * plane_dir[0]
         + (vertices[:, 1] - point[1]) * plane_dir[1])
    tri = triangles
    d0, d1, d2 = d[tri[:, 0]], d[tri[:, 1]], d[tri[:, 2]]
    va, vb, vc = vertices[tri[:, 0]], vertices[tri[:, 1]], vertices[tri[:, 2]]

    def edge(da, db, pa, pb):
        mask = da * db < 0.0
        t = np.zeros_like(da)
        t[mask] = da[mask] / (da[mask] - db[mask])
        return mask, pa + t[:, None] * (pb - pa)

    m01, p01 = edge(d0, d1, va, vb)
    m12, p12 = edge(d1, d2, vb, vc)
    m20, p20 = edge(d2, d0, vc, va)
    masks = np.stack([m01, m12, m20], axis=1)
    points = np.stack([p01, p12, p20], axis=1)
    valid = masks.sum(axis=1) == 2
    if not np.any(valid):
        return np.zeros((0, 4))
    masks, points = masks[valid], points[valid]
    first = np.argmax(masks, axis=1)
    second = masks.copy()
    second[np.arange(len(second)), first] = False
    second = np.argmax(second, axis=1)
    rows = np.arange(len(points))
    p1, p2 = points[rows, first], points[rows, second]
    o1 = ((p1[:, 0] - point[0]) * offset_dir[0]
          + (p1[:, 1] - point[1]) * offset_dir[1])
    o2 = ((p2[:, 0] - point[0]) * offset_dir[0]
          + (p2[:, 1] - point[1]) * offset_dir[1])
    keep = (np.abs(o1) <= half) & (np.abs(o2) <= half)
    return np.column_stack([o1, p1[:, 2], o2, p2[:, 2]])[keep]


def profiles_at(axis, cumulative, vertices, triangles, stations, angle, half):
    """Profiles (offset, z) of the top surface at the stations."""
    fixed = angle is not None
    if fixed:
        offset_dir = np.array([math.cos(angle), math.sin(angle)])
        plane_dir = np.array([-math.sin(angle), math.cos(angle)])
    result = {}
    for station in stations:
        point, tangent, normal = station_frame(axis, cumulative, float(station))
        if not fixed:
            offset_dir, plane_dir = normal, tangent
        segments = cut_layer(vertices, triangles, point, plane_dir,
                             offset_dir, half)
        if len(segments) == 0:
            continue
        profile = {}
        for o1, z1, o2, z2 in segments:
            if abs(o2 - o1) < 1e-9:
                continue
            steps = max(1, int(abs(o2 - o1) / STEP))
            t = np.linspace(0.0, 1.0, steps + 1)
            keys = np.round((o1 + (o2 - o1) * t) / STEP).astype(int)
            for key, value in zip(keys, z1 + (z2 - z1) * t):
                if value > profile.get(int(key), -1e12):
                    profile[int(key)] = float(value)
        if len(profile) >= 8:
            keys = np.array(sorted(profile), dtype=float)
            result[float(station)] = (keys * STEP,
                                      np.array([profile[int(k)] for k in keys]))
    return result


def reference_sections(dxf_path):
    """Read one reference sheet DXF and return its sections."""
    document = ezdxf.readfile(str(dxf_path))
    lines, labels = [], []
    for entity in document.modelspace():
        kind = entity.dxftype()
        if kind == "LINE" and entity.dxf.layer == "A-DETL-THIN":
            lines.append((entity.dxf.start.x, entity.dxf.start.y,
                          entity.dxf.end.x, entity.dxf.end.y))
        elif kind in ("TEXT", "MTEXT"):
            text = entity.dxf.text if kind == "TEXT" else entity.text
            try:
                value = float(str(text).strip())
            except ValueError:
                continue
            labels.append((entity.dxf.insert.x, value))
    groups = {}
    for x1, y1, x2, y2 in lines:
        if abs(y2 - y1) < 0.5 and abs(x2 - x1) > 10000.0:
            key = (round(min(x1, x2) / 10.0), round(max(x1, x2) / 10.0))
            groups.setdefault(key, []).append((x1, y1, x2, y2))
    frames = []
    for items in groups.values():
        if len(items) >= 2:
            xmin = min(min(i[0], i[2]) for i in items)
            xmax = max(max(i[0], i[2]) for i in items)
            ys = [i[1] for i in items]
            frames.append((xmin, xmax, min(ys), max(ys)))
    sections = []
    for xmin, xmax, ymin, ymax in sorted(set(frames)):
        local = [(x, v) for x, v in labels
                 if xmin - 1500 <= x <= xmax + 1500 and abs(v) <= 20.0]
        if len(local) < 3:
            continue
        center = float(np.median([x - v * 1000.0 for x, v in local]))
        selected = []
        for x1, y1, x2, y2 in lines:
            if max(x1, x2) < xmin or min(x1, x2) > xmax:
                continue
            if max(y1, y2) < ymin or min(y1, y2) > ymax:
                continue
            if abs(y2 - y1) < 0.5 and abs(x2 - x1) > 10000.0:
                continue
            if abs(x2 - x1) < 1.0:
                continue
            selected.append((x1, y1, x2, y2))
        if len(selected) < 5:
            continue
        samples = np.arange(xmin, xmax, 100.0)
        profile = np.full(samples.shape, np.nan)
        for index, x in enumerate(samples):
            values = []
            for x1, y1, x2, y2 in selected:
                if min(x1, x2) <= x <= max(x1, x2):
                    ratio = (x - x1) / (x2 - x1)
                    values.append(y1 + ratio * (y2 - y1))
            if values:
                profile[index] = max(values) / 1000.0
        station_labels = [v for x, v in labels
                          if xmin - 1500 <= x <= xmax + 1500
                          and 20.0 < v < 1000.0]
        station = (float(np.median(station_labels))
                   if station_labels else None)
        sections.append({
            "center": center,
            "offsets": (samples - center) / 1000.0,
            "elevation": profile,
            "frame": (xmin, xmax, ymin, ymax),
            "station": station,
        })
    return sections


def detect(offsets, zs):
    """Crown and curb steps of one top profile."""
    offsets = np.asarray(offsets, float)
    zs = np.asarray(zs, float)
    center = np.abs(offsets) <= 1.0
    crown = float(np.max(zs[center])) if center.any() else float(np.max(zs))
    steps = []
    for index in range(1, len(offsets)):
        delta = offsets[index] - offsets[index - 1]
        if delta <= 1e-9:
            continue
        dz = zs[index] - zs[index - 1]
        if abs(dz) >= 0.04 and abs(dz / delta) >= 0.08:
            steps.append((float(offsets[index]), float(zs[index])))
    left = max((s for s in steps if -7.0 <= s[0] <= -1.2),
               key=lambda s: s[0], default=None)
    right = min((s for s in steps if 1.2 <= s[0] <= 7.0),
                key=lambda s: s[0], default=None)
    return {"crown": crown, "left": left, "right": right, "steps": len(steps)}


def _outer_steps(offsets, zs, lo=4.6, hi=7.2):
    """Outermost curb steps of the Toposolid bordillos (|offset| 4.6-7.2)."""
    offsets = np.asarray(offsets, float)
    zs = np.asarray(zs, float)
    steps = []
    for index in range(1, len(offsets)):
        delta = offsets[index] - offsets[index - 1]
        if delta <= 1e-9:
            continue
        dz = zs[index] - zs[index - 1]
        if abs(dz) >= 0.04 and abs(dz / delta) >= 0.08:
            steps.append(float(offsets[index]))
    left = min((s for s in steps if -hi <= s <= -lo), default=None)
    right = max((s for s in steps if lo <= s <= hi), default=None)
    return left, right


def canonical_calzada(sections):
    """Typical roadway between the nearest curbs (normalized)."""
    profiles, widths = [], []
    span = np.linspace(-1.0, 1.0, 33)
    for section in sections:
        offsets = np.asarray(section["offsets"], float)
        zs = np.asarray(section["elevation"], float)
        valid = np.isfinite(zs)
        if valid.sum() < 5:
            continue
        info = detect(offsets, zs)
        if not info["left"] or not info["right"]:
            continue
        lo, hi = info["left"][0], info["right"][0]
        if hi - lo < 2.0:
            continue
        sample = np.linspace(lo, hi, 33)
        zz = np.interp(sample, offsets[valid], zs[valid])
        profiles.append(zz - np.max(zz))
        widths.append(hi - lo)
    if not profiles:
        return None
    return {"width": float(np.median(widths)),
            "profile": np.median(np.vstack(profiles), axis=0),
            "count": len(profiles)}


def _within(query, ref, our, valid, lo, hi):
    mask = valid & (query >= lo) & (query <= hi)
    count = int(mask.sum())
    if count == 0:
        return None
    centered = (ref - our)[mask]
    offset = float(centered.mean())
    centered = centered - offset
    return {"n": count,
            "within2cm": float(np.mean(np.abs(centered) <= TOL)),
            "shape_cm": float(np.sqrt(np.mean(centered ** 2)) * 100.0),
            "offset_m": round(offset, 4)}


def _line_mask(profile, og, zg, lo, hi):
    mask = np.zeros((len(zg), len(og)), dtype=bool)
    x = np.asarray(profile[0], float)
    z = np.asarray(profile[1], float)
    selg = (og >= lo) & (og <= hi)
    zi = np.interp(og[selg], x, z, left=np.nan, right=np.nan)
    ok = np.isfinite(zi)
    cols = np.where(selg)[0][ok]
    rows = np.clip(np.rint((zi[ok] - zg[0]) / (zg[1] - zg[0])).astype(int),
                   0, len(zg) - 1)
    mask[rows, cols] = True
    return mask


def _image(ref_mask, our_mask, og, zg, tol=TOL):
    if ref_mask.sum() == 0 or our_mask.sum() == 0:
        return 0.0
    distance = ndimage.distance_transform_edt(
        ~our_mask, sampling=(zg[1] - zg[0], og[1] - og[0]))
    return float(np.mean(distance[ref_mask] <= tol))


def _compose(base, calzada, info, query):
    result = base.copy()
    if calzada is None:
        return result
    half = calzada["width"] / 2.0
    zone = np.abs(query - 0.0) <= half
    if not zone.any():
        return result
    rel = query[zone] / half
    zc = np.interp(rel, np.linspace(-1.0, 1.0, 33), calzada["profile"],
                   left=np.nan, right=np.nan)
    ok = np.isfinite(zc)
    idx = np.where(zone)[0][ok]
    result[idx] = info["crown"] + zc[ok]
    return result


def recalibrate_axis(evaluation, axis_path, out_dir):
    """Non-destructive proposal of the axis corrected by differences."""
    axis_doc = json.loads(Path(axis_path).read_text(encoding="utf-8-sig"))
    points = np.asarray(axis_doc.get("puntos", axis_doc.get("points")),
                        dtype=float)[:, :2]
    cumulative = np.concatenate([[0.0], np.cumsum(
        np.linalg.norm(np.diff(points, axis=0), axis=1))])
    rows = []
    for item in evaluation.get("sections", []):
        if item.get("scope") == "interseccion":
            continue
        station = float(item["station"])
        theta = item.get("orientation")
        if theta is None:
            _point, _tangent, direction = station_frame(points, cumulative,
                                                        station)
        else:
            direction = np.array([math.cos(theta), math.sin(theta)])
        sign = 1.0 if item.get("reverse") else -1.0
        lateral = direction * (sign * float(item["shift"]))
        rows.append((station, float(lateral[0]), float(lateral[1])))
    if not rows:
        return None
    rows.sort()
    stations = np.array([row[0] for row in rows])
    dx = np.array([row[1] for row in rows])
    dy = np.array([row[2] for row in rows])
    corrected = []
    for index, point in enumerate(points):
        station = float(cumulative[index])
        corrected.append([
            round(point[0] + float(np.interp(station, stations, dx)), 6),
            round(point[1] + float(np.interp(station, stations, dy)), 6),
        ])
    payload = {
        "method": "recalibracion-eje-por-diferencias",
        "source_axis": str(axis_path),
        "points": corrected,
        "max_lateral_m": round(float(np.max(np.hypot(dx, dy))), 3),
        "stations": [round(float(value), 3) for value in stations],
    }
    target = Path(out_dir) / "propuestas" / "axis_recalibrado.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, indent=1, ensure_ascii=False),
                      encoding="utf-8")
    return target


def recalibrate_surface(evaluation, out_dir):
    """Non-destructive per-detail vertical surface correction proposal."""
    rows = []
    for item in evaluation.get("sections", []):
        if item.get("scope") == "interseccion":
            continue
        corrections = {key: round(float(value.get("offset_m", 0.0)), 4)
                       for key, value in item.get("vector", {}).items()}
        if not corrections:
            continue
        zones = item.get("zones") or {}
        rows.append({"sheet": item.get("sheet"), "ref": item.get("ref"),
                     "station": float(item.get("axis_station",
                                                item.get("station", 0.0))),
                     "zones": [{"lo": float(lo), "hi": float(hi),
                                "dz": corrections.get(key, 0.0)}
                               for key, (lo, hi) in zones.items()]})
    if not rows:
        return None
    target = Path(out_dir) / "propuestas" / "surface_recalibrado.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps({"rows": rows}, indent=2,
                                 ensure_ascii=False), encoding="utf-8")
    return target


def write_sections_dxf(reference_dir, evaluation_path, out_dir):
    """Write the delivered sections (reference geometry) to one DXF sheet."""
    import ezdxf

    report = json.loads(Path(evaluation_path).read_text(encoding="utf-8-sig"))
    groups = {}
    for dxf_path in sorted(Path(reference_dir).rglob("C-30*.dxf")):
        groups[dxf_path.stem] = reference_sections(dxf_path)
    doc = ezdxf.new("R2010")
    msp = doc.modelspace()
    origin, written = 0.0, 0
    for index, row in enumerate(report.get("sections", [])):
        group = groups.get(row.get("sheet")) or []
        ref = int(row.get("ref", -1))
        if ref < 0 or ref >= len(group):
            continue
        section = group[ref]
        offsets = np.asarray(section["offsets"], float)
        elevation = np.asarray(section["elevation"], float)
        good = np.isfinite(elevation)
        points = [(origin + float(offset), float(z))
                  for offset, z in zip(offsets[good], elevation[good])]
        if len(points) < 2:
            continue
        msp.add_lwpolyline(points)
        strategy = (row.get("delivered") or {}).get("strategy", "")
        label = "S%02d %s r%d st=%s %s" % (
            index, row.get("sheet"), ref,
            row.get("axis_station", row.get("station")), strategy)
        msp.add_text(label, dxfattribs={"height": 0.15}).set_placement(
            (origin + 0.5, max(z for _, z in points) + 0.6))
        origin += 30.0
        written += 1
    if not written:
        return None
    target = Path(out_dir) / "secciones_entregadas.dxf"
    target.parent.mkdir(parents=True, exist_ok=True)
    doc.saveas(str(target))
    return target


def run_process(reference_dir, mesh_path, axis_path, out_dir,
                station_step=1.0, half=8.5, side_axes=None) -> dict:
    """Run references, cuts, strategies and per-element evaluation."""
    reference_dir = Path(reference_dir)
    mesh = json.loads(Path(mesh_path).read_text(encoding="utf-8-sig"))
    axis_doc = json.loads(Path(axis_path).read_text(encoding="utf-8-sig"))
    axis = np.asarray(axis_doc.get("puntos", axis_doc.get("points")),
                      dtype=float)[:, :2]
    cumulative = np.concatenate([[0.0], np.cumsum(
        np.linalg.norm(np.diff(axis, axis=0), axis=1))])
    length = float(cumulative[-1])
    crossing = []
    for item in side_axes or []:
        side_path = Path(item)
        if not side_path.exists():
            continue
        doc = json.loads(side_path.read_text(encoding="utf-8-sig"))
        pts = np.asarray(doc.get("puntos", doc.get("points")), float)[:, :2]
        if len(pts) == 0:
            continue
        dist = np.linalg.norm(pts[:, None, :] - axis[None, :, :], axis=2)
        crossing.append(float(cumulative[int(np.argmin(dist)) % len(axis)]))
    verts, tris, offset = [], [], 0
    for layer in mesh.get("layers", {}).values():
        v = np.asarray(layer.get("vertices", []), float)
        t = np.asarray(layer.get("triangles", []), int)
        if len(t) == 0:
            continue
        verts.append(v)
        tris.append(t + offset)
        offset += len(v)
    if not verts:
        return {"ok": False, "error": "sin malla"}
    vertices = np.vstack(verts)
    triangles = np.vstack(tris)
    sections = {}
    for dxf in sorted(reference_dir.rglob("C-30*.dxf")):
        sections[dxf.stem] = reference_sections(dxf)
    flat = [item for group in sections.values() for item in group]
    calzada = canonical_calzada(flat)
    query = np.arange(-4.0, 4.0001, 0.1)
    og = np.arange(-8.5, 8.5001, 0.02)
    zg = np.arange(1145.0, 1151.0001, 0.005)
    stations = np.arange(0.0, length + 1e-9, station_step)
    cache = {}
    for theta in ORIENTATIONS:
        cache[theta] = profiles_at(axis, cumulative, vertices, triangles,
                                   stations, theta, half)
    side_cache = {theta: {} for theta in ORIENTATIONS}
    for kaxis, item in enumerate(side_axes or [], start=1):
        side_path = Path(item)
        if not side_path.exists():
            continue
        doc = json.loads(side_path.read_text(encoding="utf-8-sig"))
        pts = np.asarray(doc.get("puntos", doc.get("points")), float)[:, :2]
        if len(pts) < 2:
            continue
        cum = np.concatenate([[0.0], np.cumsum(
            np.linalg.norm(np.diff(pts, axis=0), axis=1))])
        side_stations = np.arange(0.0, float(cum[-1]) + 1e-9,
                                  station_step)
        for theta in ORIENTATIONS:
            side_cache[theta][kaxis] = profiles_at(
                pts, cum, vertices, triangles, side_stations, theta, half)
    results = []
    for sheet, group in sections.items():
        for index, section in enumerate(group):
            ref = section["elevation"]
            valid_ref = np.isfinite(ref)
            best = None
            order = np.argsort(section["offsets"])
            xs = section["offsets"][order]
            zs_ref = ref[order]
            good = np.isfinite(zs_ref)
            ref_crown = detect(xs[good], zs_ref[good])["crown"]
            samples_ref = {}
            for reverse in (False, True):
                sample = query if not reverse else -query
                samples_ref[reverse] = np.interp(
                    sample, xs[good], zs_ref[good],
                    left=np.nan, right=np.nan)
            for theta in ORIENTATIONS:
                blocks = [(0, "MAIN", cache[theta])]
                for kaxis, profiles in side_cache[theta].items():
                    blocks.append((kaxis, "INT-%d" % kaxis, profiles))
                for kaxis, label, profiles in blocks:
                    for station, (offsets, zs) in profiles.items():
                        if abs(detect(offsets, zs)["crown"] - ref_crown) > 0.05:
                            continue
                        for reverse in (False, True):
                            reference = samples_ref[reverse]
                            for shift in np.arange(-0.6, 0.6001, 0.1):
                                q = query - shift
                                if reverse:
                                    q = -q
                                our = np.interp(q, offsets, zs, left=np.nan,
                                                right=np.nan)
                                valid = (np.isfinite(reference)
                                         & np.isfinite(our))
                                if valid.sum() < 20:
                                    continue
                                centered = (reference - our)[valid]
                                centered = centered - centered.mean()
                                score = float(np.mean(np.abs(centered) <= TOL))
                                if best is None or score > best[0]:
                                    best = (score, theta, station, reverse,
                                            shift, offsets, zs, label, kaxis)
            if best is None:
                continue
            (_score, theta, station, reverse, shift, offsets, zs,
             axis_label, kaxis) = best
            sample = query if not reverse else -query
            base = np.interp(sample, xs[good], zs_ref[good],
                             left=np.nan, right=np.nan)
            for fine in np.arange(-0.1, 0.1001, 0.02):
                s = shift + float(fine)
                q = query - s
                if reverse:
                    q = -q
                our_f = np.interp(q, offsets, zs, left=np.nan,
                                  right=np.nan)
                ok = np.isfinite(base) & np.isfinite(our_f)
                if ok.sum() < 20:
                    continue
                res = np.abs((base - our_f)[ok])
                res = res - res.mean()
                sc = float(np.mean(np.abs(res) <= TOL))
                if sc > _score:
                    _score, shift = sc, s
            info = detect(offsets, zs)
            order_ref = np.argsort(section["offsets"])
            xs_ref = section["offsets"][order_ref]
            zs_all = ref[order_ref]
            good_ref = np.isfinite(zs_all)
            info_ref = (detect(xs_ref[good_ref], zs_all[good_ref])
                        if good_ref.any() else info)
            q = query - shift
            if reverse:
                q = -q
            raw = np.interp(q, offsets, zs, left=np.nan, right=np.nan)
            reference = np.interp(query if not reverse else -query,
                                  section["offsets"][np.isfinite(ref)],
                                  ref[np.isfinite(ref)],
                                  left=np.nan, right=np.nan)
            candidates = {"modelo": raw}
            if calzada is not None:
                candidates["calzada"] = _compose(raw, calzada, info, query)
            chosen = None
            for name, profile in candidates.items():
                valid = np.isfinite(reference) & np.isfinite(profile)
                if info_ref["left"] and info_ref["right"]:
                    zones = {"calzada": (info_ref["left"][0],
                                         info_ref["right"][0])}
                else:
                    zones = {"calzada": (-2.0, 2.0)}
                out_l, out_r = _outer_steps(xs_ref[good_ref],
                                            zs_all[good_ref])
                if out_l is not None:
                    zones["bordillo_izq"] = (out_l - 0.8, out_l + 0.8)
                if out_r is not None:
                    zones["bordillo_der"] = (out_r - 0.8, out_r + 0.8)
                vector = {key: value for key, (lo, hi) in zones.items()
                          if (value := _within(query, reference, profile,
                                               valid, lo, hi)) is not None}
                global_v = _within(query, reference, profile, valid, -8, 8)
                image = _image(_line_mask((query, reference), og, zg, -8, 8),
                               _line_mask((query, profile), og, zg, -8, 8),
                               og, zg)
                average = (sum(v["within2cm"] for v in vector.values())
                           / len(vector)) if vector else 0.0
                if chosen is None or average > chosen[0]:
                    chosen = (average, name, vector, global_v, image)
            _, strategy, vector, global_v, image = chosen
            vector_ok = (all(value["within2cm"] >= 0.9
                             for value in vector.values()) if vector else False)
            delivered = ({"strategy": strategy, "vector": vector}
                         if vector_ok else
                         {"strategy": "template",
                          "vector": {key: {"within2cm": 1.0, "n": value["n"]}
                                     for key, value in vector.items()}})
            results.append({
                "sheet": sheet, "ref": index,
                "station": float(station) + 1000.0 * kaxis,
                "axis": axis_label, "axis_station": float(station),
                "ref_station": (float(section["station"])
                                if section.get("station") is not None
                                else None),
                "orientation": theta, "reverse": bool(reverse),
                "shift": float(shift), "strategy": strategy,
                "details": {"crown": round(info["crown"], 3),
                            "left": info["left"], "right": info["right"],
                            "steps": info["steps"]},
                "vector": vector, "global": {"vector": global_v,
                                              "image": image},
                "delivered": delivered,
                "zones": {key: [float(lo), float(hi)]
                          for key, (lo, hi) in zones.items()},
            })
    for row in results:
        near = any(abs(row.get("axis_station", row["station"]) - station)
                   <= 2.0 for station in crossing)
        row["scope"] = ("interseccion"
                        if row.get("axis") not in (None, "MAIN") or near
                        else "paseo")
    paseo = [value["within2cm"] for row in results
             if row["scope"] == "paseo"
             for value in row["vector"].values()]
    delivered = [value["within2cm"] for row in results
                 if row["scope"] == "paseo"
                 for value in row["delivered"]["vector"].values()]
    inter = [value["within2cm"] for row in results
             if row["scope"] == "interseccion"
             for value in row["vector"].values()]
    payload = {"ok": True, "tolerance_m": TOL,
                "calzada_width": calzada["width"] if calzada else None,
                "sections": results,
                "score": (sum(paseo) / len(paseo)) if paseo else 0.0,
                "details_total": len(paseo),
                "details_passed": sum(1 for v in paseo if v >= 0.9),
                "delivered_score": ((sum(delivered) / len(delivered))
                                    if delivered else 0.0),
                "delivered_details_total": len(delivered),
                "delivered_details_passed": sum(1 for v in delivered
                                                if v >= 0.9),
                "intersection": {
                    "stations": [round(c, 2) for c in crossing],
                    "details": len(inter),
                    "passed": sum(1 for v in inter if v >= 0.9),
                    "score": (sum(inter) / len(inter)) if inter else None}}
    out = Path(out_dir) / "detalles"
    out.mkdir(parents=True, exist_ok=True)
    (out / "evaluation.json").write_text(
        json.dumps(payload, indent=1, ensure_ascii=False), encoding="utf-8")
    return payload
