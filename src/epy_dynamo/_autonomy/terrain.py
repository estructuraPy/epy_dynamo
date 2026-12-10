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
