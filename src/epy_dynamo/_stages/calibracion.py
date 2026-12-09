"""Etapa de calibración del perfil contra las secciones del ZIP.

Sigue las instrucciones de ``docs/EVALUACION_GENERACION.md``:

1. Extrae las 27 referencias (C-301..C-305) y corta el C-ROAD del 3D en
   estaciones finas, con la normal del eje y las orientaciones de las marcas
   ``_ANM-LineaCorte``.
2. Casa cada referencia por estación + orientación + shift + sentido.
3. Regla del perfil: **el perfil es en el centro de la calzada, en el punto
   más alto (corona)**. El datum vertical de cada sección se ancla al centro
   (``center_window``) y el porcentaje de puntos dentro de 2 cm se mide sobre
   los puntos cubiertos.
4. Una sección pasa si ``within2cm >= pass_fraction`` (0.90); la generación
   pasa si pasan >= 90 % de las 27 secciones.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np

from epy_dynamo._core._config import PipelineConfig
from epy_dynamo._stages.base import stage_dir, write_status

ROAD_LAYER = "C-ROAD"
SHEETS = ["C-301", "C-302", "C-303", "C-304", "C-305"]
TOL = 0.05
PASS_FRACTION = 0.90
CENTER_WINDOW = 0.5


def center_crown(offsets, elevation, window=CENTER_WINDOW):
    """Cota del centro de la calzada en el punto mas alto (corona)."""
    offsets = np.asarray(offsets, dtype=float)
    elevation = np.asarray(elevation, dtype=float)
    valid = np.isfinite(elevation) & (np.abs(offsets) <= window)
    if not np.any(valid):
        valid = np.isfinite(elevation)
    if not np.any(valid):
        return float("nan")
    return float(np.max(elevation[valid]))


def _center_index(query):
    return int(np.argmin(np.abs(query)))


def _reference_tools(root: Path):
    tools = root / "stages" / "00_shared" / "tools"
    if str(tools) not in sys.path:
        sys.path.insert(0, str(tools))
    from validate_example import load, reference_sections

    return load, reference_sections


def _distance(a, b) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _main_chain(lines):
    segments = []
    for entry in lines:
        if not isinstance(entry, list) or len(entry) < 7:
            continue
        if str(entry[0]).strip().upper() != "EJE":
            continue
        segments.append(((float(entry[1]), float(entry[2])),
                         (float(entry[4]), float(entry[5]))))
    chains = []
    remaining = segments[:]
    while remaining:
        free = []
        for index, (a, b) in enumerate(remaining):
            if not any(j != index and (_distance(a, c) <= TOL
                                       or _distance(a, d) <= TOL)
                       for j, (c, d) in enumerate(remaining)):
                free.append((index, 0))
            if not any(j != index and (_distance(b, c) <= TOL
                                       or _distance(b, d) <= TOL)
                       for j, (c, d) in enumerate(remaining)):
                free.append((index, 1))
        if free:
            index, end = max(
                free, key=lambda item: remaining[item[0]][item[1]][1])
            first = remaining.pop(index)
            current = first[1] if end == 0 else first[0]
            points = [first[0], first[1]]
            if end == 1:
                points.reverse()
        else:
            index = max(range(len(remaining)),
                        key=lambda i: _distance(*remaining[i]))
            first = remaining.pop(index)
            current = first[1]
            points = [first[0], first[1]]
        changed = True
        while changed:
            changed = False
            for index, (a, b) in enumerate(remaining):
                if _distance(a, current) <= TOL:
                    points.append(b)
                    current = b
                    remaining.pop(index)
                    changed = True
                    break
                if _distance(b, current) <= TOL:
                    points.append(a)
                    current = a
                    remaining.pop(index)
                    changed = True
                    break
        chain = []
        for point in points:
            if not chain or _distance(chain[-1], point) > 1e-6:
                chain.append(point)
        if len(chain) >= 2:
            length = sum(_distance(chain[i], chain[i + 1])
                         for i in range(len(chain) - 1))
            chains.append({"points": chain, "length": length})
    chains.sort(key=lambda item: item["length"], reverse=True)
    return chains


def _axis_at(points, station):
    remaining = station
    for index in range(len(points) - 1):
        a, b = points[index], points[index + 1]
        length = _distance(a, b)
        if length <= 1e-9:
            continue
        if remaining <= length or index == len(points) - 2:
            ratio = max(0.0, min(1.0, remaining / length))
            x = a[0] + (b[0] - a[0]) * ratio
            y = a[1] + (b[1] - a[1]) * ratio
            tx = (b[0] - a[0]) / length
            ty = (b[1] - a[1]) / length
            return (x, y), (tx, ty)
        remaining -= length
    return points[-1], (1.0, 0.0)


def _triangle_plane_segment(triangle, tangent, origin):
    distances = [
        (point[0] - origin[0]) * tangent[0]
        + (point[1] - origin[1]) * tangent[1]
        for point in triangle
    ]
    points = []
    for index in range(3):
        j = (index + 1) % 3
        di, dj = distances[index], distances[j]
        if abs(di) < 1e-9:
            points.append(triangle[index])
        elif di * dj < 0.0:
            ratio = di / (di - dj)
            a, b = triangle[index], triangle[j]
            points.append((
                a[0] + (b[0] - a[0]) * ratio,
                a[1] + (b[1] - a[1]) * ratio,
                a[2] + (b[2] - a[2]) * ratio,
            ))
    unique = []
    for point in points:
        if not any(_distance(point[:2], item[:2]) < 1e-6
                   and abs(point[2] - item[2]) < 1e-6 for item in unique):
            unique.append(point)
    if len(unique) < 2:
        return None
    return unique[0], unique[-1]


def _road_mesh(probe):
    for name, data in probe.get("layers", {}).items():
        if name.upper().startswith(ROAD_LAYER):
            vertices = data.get("vertices") or []
            triangles = data.get("triangles") or []
            if vertices and triangles:
                return vertices, triangles
    return None, None


def _profiles(probe, chain, stations, window, step=0.05):
    vertices, triangles = _road_mesh(probe)
    if not triangles:
        return {}
    points = chain["points"]
    profiles = {}
    for station in stations:
        origin, tangent = _axis_at(points, station)
        normal = (-tangent[1], tangent[0])
        top = {}
        for triangle in triangles:
            try:
                triangle_points = [vertices[int(index)] for index in triangle]
            except (IndexError, ValueError):
                continue
            if len(triangle_points) != 3:
                continue
            hit = _triangle_plane_segment(triangle_points, tangent, origin)
            if hit is None:
                continue
            for point in hit:
                u = ((point[0] - origin[0]) * normal[0]
                     + (point[1] - origin[1]) * normal[1])
                if abs(u) > window + 2.0:
                    continue
                key = round(u / step) * step
                if point[2] > top.get(key, -1e12):
                    top[key] = point[2]
        if top:
            offsets = np.array(sorted(top))
            elevation = np.array([top[key] for key in offsets])
            profiles[float(station)] = (offsets, elevation)
    return profiles


def _sample(offsets, elevation, query):
    return np.interp(query, offsets, elevation, left=np.nan, right=np.nan)


def _best_match(profiles, reference, query, shifts):
    valid_ref = np.isfinite(reference)
    if valid_ref.sum() < 8:
        return None
    best = None
    for station, (offsets, elevation) in profiles.items():
        for reverse in (False, True):
            for shift in shifts:
                q = query - shift
                if reverse:
                    q = -q
                sampled = _sample(offsets, elevation, q)
                valid = valid_ref & np.isfinite(sampled)
                coverage = float(valid.sum()) / len(query)
                if coverage < 0.75:
                    continue
                difference = reference[valid] - sampled[valid]
                absolute = float(np.sqrt(np.mean(difference ** 2)))
                shape = float(np.sqrt(
                    np.mean((difference - difference.mean()) ** 2)))
                score = absolute + 0.1 * shape
                if best is None or score < best["score"]:
                    best = {
                        "station": float(station),
                        "shift": float(shift),
                        "reverse": bool(reverse),
                        "absolute": absolute,
                        "shape": shape,
                        "coverage": coverage,
                        "score": float(score),
                    }
    return best


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def run(
    config: PipelineConfig,
    shape_tol: float | None = None,
    absolute_tol: float | None = None,
    window: float = 4.0,
    station_step: float | None = None,
    around: float | None = None,
    step: float = 0.25,
) -> dict:
    """Calibrate the road profile against the traced RVT sections."""
    calibration = getattr(config, "calibration", None)
    default = 0.02
    shape_tol = (calibration.shape_tol if shape_tol is None and calibration
                 else (shape_tol if shape_tol is not None else default))
    absolute_tol = (calibration.absolute_tol if absolute_tol is None and calibration
                    else (absolute_tol if absolute_tol is not None else default))
    station_step = (calibration.station_step if station_step is None and calibration
                    else (station_step if station_step is not None else 0.25))
    around = (calibration.around if around is None and calibration
              else (around if around is not None else 10.0))
    pass_fraction = (getattr(calibration, "pass_fraction", PASS_FRACTION)
                     if calibration else PASS_FRACTION)
    root = Path(config.project.root)
    out = stage_dir(config, "calibracion") / "out"
    out.mkdir(parents=True, exist_ok=True)
    acabados = root / "stages" / "05_acabados" / "out"
    eje = root / "stages" / "02_eje" / "out" / "axis_probe.json"
    probe_path = acabados / "probe_all.json"
    previous_path = out / "calibration_report.json"
    if not probe_path.is_file() or not eje.is_file():
        write_status(config, "calibracion", False,
                     "faltan el 3D completo o el eje")
        return {"ok": False, "error": "faltan entradas"}
    load, reference_sections = _reference_tools(root)
    axis = _read_json(eje)
    chains = _main_chain(axis.get("lines", []))
    if not chains:
        write_status(config, "calibracion", False,
                     "no se encontró el eje principal")
        return {"ok": False, "error": "sin eje"}
    chain = chains[0]
    stations = np.arange(0.0, chain["length"] + 1e-9, station_step)
    probe = _read_json(probe_path)
    profiles = _profiles(
        probe, chain, [float(item) for item in stations], window)
    query = np.arange(-window, window + 1e-9, step)
    shifts = np.arange(-window, window + 1e-9, 0.05)
    report = {
        "ok": True,
        "shape_tol": shape_tol,
        "absolute_tol": absolute_tol,
        "window": window,
        "station_step": station_step,
        "base_z": None,
        "our_stations": len(profiles),
        "sheets": {},
        "matches": [],
    }
    references = []
    for name in SHEETS:
        for index, section in enumerate(reference_sections(load(name))):
            reference = np.interp(
                query, section["offsets"], section["elevation"],
                left=np.nan, right=np.nan)
            references.append((name, index, reference))
    sheets = {
        name: {"references": 0, "passed": 0, "errors": []}
        for name in SHEETS
    }
    for _name, _index, reference in references:
        sheet = sheets[_name]
        sheet["references"] += 1
        valid_ref = np.isfinite(reference)
        best = None
        if valid_ref.sum() >= 8:
            for station, (offsets, elevation) in profiles.items():
                for reverse in (False, True):
                    for shift in shifts:
                        q = query - shift
                        if reverse:
                            q = -q
                        sampled = _sample(offsets, elevation, q)
                        valid = valid_ref & np.isfinite(sampled)
                        if valid.sum() < len(query) * 0.75:
                            continue
                        center = _center_index(query)
                        ref_center = float(reference[center])
                        our_center = float(sampled[center])
                        if np.isfinite(ref_center) and np.isfinite(our_center):
                            vertical = ref_center - our_center
                        else:
                            vertical = float(np.mean(difference))
                        centered = difference - vertical
                        within = float(np.mean(np.abs(centered) <= absolute_tol))
                        absolute = float(np.sqrt(np.mean(difference ** 2)))
                        shape = float(np.sqrt(np.mean(centered ** 2)))
                        if best is None or within > best["within2cm"]:
                            best = {
                                "station": float(station),
                                "shift": float(shift),
                                "reverse": bool(reverse),
                                "absolute": absolute,
                                "shape": shape,
                                "offset": vertical,
                                "center_reference": ref_center,
                                "center_model": our_center,
                                "within2cm": within,
                                "coverage": float(valid.sum()) / len(query),
                            }
        if best is None:
            sheet["errors"].append(
                {"reference": _index, "ok": False,
                 "error": "sin cobertura"})
            continue
        ok = best["within2cm"] >= pass_fraction
        if ok:
            sheet["passed"] += 1
        entry = {"reference": _index, "ok": ok, **best}
        sheet["errors"].append(entry)
        report["matches"].append({"sheet": _name, **entry})
    report["sheets"] = sheets
    refine_stations = set()
    for match in report["matches"]:
        station = match.get("station")
        if station is None:
            continue
        start = max(0.0, float(station) - 0.5)
        end = min(chain["length"], float(station) + 0.5)
        value = start
        while value <= end + 1e-9:
            refine_stations.add(round(value, 4))
            value += 0.05
    refine_profiles = _profiles(probe, chain, sorted(refine_stations), window)
    fine_shifts = np.arange(-0.25, 0.25 + 1e-9, 0.025)
    by_ref = {(name, index): reference
              for name, index, reference in references}
    for name, sheet in report["sheets"].items():
        for entry in sheet["errors"]:
            if "station" not in entry:
                continue
            reference = by_ref[(name, entry["reference"])]
            valid_ref = np.isfinite(reference)
            best = {key: entry[key] for key in (
                "station", "shift", "reverse", "shape", "absolute",
                "offset", "within2cm", "center_reference", "center_model",
                "coverage")}
            for station, (offsets, elevation) in refine_profiles.items():
                if abs(float(station) - best["station"]) > 0.5 + 1e-9:
                    continue
                for reverse in (False, True):
                    for dshift in fine_shifts:
                        shift = best["shift"] + float(dshift)
                        q = query - shift
                        if reverse:
                            q = -q
                        sampled = _sample(offsets, elevation, q)
                        valid = valid_ref & np.isfinite(sampled)
                        if valid.sum() < len(query) * 0.75:
                            continue
                        center = _center_index(query)
                        ref_center = float(reference[center])
                        our_center = float(sampled[center])
                        if np.isfinite(ref_center) and np.isfinite(our_center):
                            vertical = ref_center - our_center
                        else:
                            vertical = float(np.mean(difference))
                        centered = difference - vertical
                        within = float(np.mean(np.abs(centered) <= absolute_tol))
                        absolute = float(np.sqrt(np.mean(difference ** 2)))
                        shape = float(np.sqrt(np.mean(centered ** 2)))
                        if within > best["within2cm"]:
                            best = {
                                "station": float(station),
                                "shift": float(shift),
                                "reverse": bool(reverse),
                                "absolute": absolute,
                                "shape": shape,
                                "offset": vertical,
                                "center_reference": ref_center,
                                "center_model": our_center,
                                "within2cm": within,
                                "coverage": float(valid.sum()) / len(query),
                            }
            for key, value in best.items():
                entry[key] = value
            entry["ok"] = best["within2cm"] >= pass_fraction
    report["matches"] = [
        {"sheet": name, **entry}
        for name, sheet in report["sheets"].items()
        for entry in sheet["errors"]
    ]
    for sheet in report["sheets"].values():
        sheet["passed"] = sum(
            1 for entry in sheet["errors"] if entry.get("ok"))

    entries = [item for item in report["matches"] if "shape" in item]
    if entries:
        shapes = np.array([item["shape"] for item in entries])
        absolutes = np.array([item["absolute"] for item in entries])
        report["summary"] = {
            "references": len(entries),
            "shape_median": float(np.median(shapes)),
            "shape_p90": float(np.percentile(shapes, 90)),
            "shape_max": float(shapes.max()),
            "absolute_median": float(np.median(absolutes)),
            "absolute_p90": float(np.percentile(absolutes, 90)),
            "absolute_max": float(absolutes.max()),
            "passed": int(sum(1 for item in entries if item["ok"])),
        }
    (out / "calibration_report.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    corrected = [
        {"sheet": item["sheet"], "reference": item["reference"],
         "station": item["station"], "shift": item["shift"],
         "reverse": item["reverse"]}
        for item in report["matches"] if "station" in item
    ]
    (out / "axis_corrected.json").write_text(
        json.dumps({"chain": 0, "points": corrected},
                   indent=2, ensure_ascii=False), encoding="utf-8")
    summary = report.get("summary", {})
    ok = bool(entries) and summary.get("passed", 0) == len(entries)
    write_status(config, "calibracion", ok,
                 "calibración fina de perfil", summary)
    return report
