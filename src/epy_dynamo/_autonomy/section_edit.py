"""Per-section top-surface edits for the user review loop.

Convention (30_ModeloFisico/validation/section_chk.md):
- green circle/oval enclosing an area: ADD what is missing
  (``attach_reference_symbols``, ``--symbols``);
- red circle/oval enclosing an area: REMOVE what is extra
  (``lower_outer_shoulders``, ``--remove-face``);
- blue rectangle enclosing an area: that area is CORRECT, do not touch it;
- no marks: the section is approved.

The user reviews one section at a time.  Green marks add missing reference
symbols/blocks; red marks remove extra geometry (vertical face/grada);
blue rectangles confirm the enclosed area is already correct.  Then the
app renders the reference and delivery PNGs for that section.

CLI::

    python -m epy_dynamo._autonomy.section_edit \
        --dxf SECCIONES_REALES_ENTREGA.dxf --section 1 \
        --index .work/sections_index.epyx \
        --reference 60_Dibujo/referencia \
        --reference-dxf 60_Dibujo/referencia/C-301.dxf --symbols \
        --out-images 30_ModeloFisico/validation

    # red mark: add --remove-face (then re-render; do not combine with the
    # green add unless the user marked both)

"""

from __future__ import annotations

import argparse
import contextlib
import os
import shutil
from pathlib import Path

import ezdxf
from ezdxf.math import Vec3

SECTION_SPACING = 30.0
TOP_LAYER = "A-DETL-THIN"
FILL_LAYER = "A-DETL-GENF"


def _in_row(y: float, y0: float, half: float = 4.0) -> bool:
    return y0 - half <= y <= y0 + half


def _line_points(entity):
    return ((float(entity.dxf.start.x), float(entity.dxf.start.y)),
            (float(entity.dxf.end.x), float(entity.dxf.end.y)))


def _face_candidates(msp, y0: float, top: float) -> list[dict]:
    faces = []
    for entity in msp.query("LINE"):
        if entity.dxf.layer != TOP_LAYER:
            continue
        (x1, y1), (x2, y2) = _line_points(entity)
        if not (_in_row(y1, y0) and _in_row(y2, y0)):
            continue
        if abs(x2 - x1) > 1e-3:
            continue
        height = abs(y2 - y1)
        if not 0.04 <= height <= 0.55:
            continue
        upper = max(y1, y2)
        if upper < top - 0.05:
            continue
        faces.append({"x": (x1 + x2) / 2.0, "top": upper,
                      "bottom": min(y1, y2), "height": height,
                      "entity": entity})
    return faces


def _top_in_band(msp, y0: float, lo: float, hi: float) -> float | None:
    values = []
    for entity in msp.query("LINE"):
        if entity.dxf.layer != TOP_LAYER:
            continue
        (x1, y1), (x2, y2) = _line_points(entity)
        if not (_in_row(y1, y0) and _in_row(y2, y0)):
            continue
        if max(x1, x2) < lo or min(x1, x2) > hi:
            continue
        if abs(x2 - x1) < 1e-9:
            continue
        for x in (lo, hi):
            if min(x1, x2) <= x <= max(x1, x2):
                values.append(y1 + (x - x1) / (x2 - x1) * (y2 - y1))
        if lo <= x1 <= hi:
            values.append(y1)
        if lo <= x2 <= hi:
            values.append(y2)
    for entity in msp.query("HATCH"):
        if entity.dxf.layer != FILL_LAYER:
            continue
        for path in entity.paths:
            for vertex in getattr(path, "vertices", []):
                x, y = float(vertex[0]), float(vertex[1])
                if lo <= x <= hi and _in_row(y, y0):
                    values.append(y)
    if not values:
        return None
    return max(values)


def _shift_entity(entity, outer, dz: float, y_floor: float) -> None:
    kind = entity.dxftype()
    try:
        if kind == "LINE":
            if entity.dxf.layer not in (TOP_LAYER, "G-ANNO-DIMS",
                                        "C-ROAD"):
                return
            (x1, y1), (x2, y2) = _line_points(entity)
            if not (outer(x1) and outer(x2)):
                return
            if max(y1, y2) < y_floor:
                return
            entity.dxf.start = (x1, y1 - dz, 0)
            entity.dxf.end = (x2, y2 - dz, 0)
        elif (kind == "HATCH"
              and entity.dxf.layer in (FILL_LAYER, "C-ROAD")):
            for path in entity.paths:
                vertices = getattr(path, "vertices", None)
                if not vertices:
                    continue
                path.vertices = [
                    Vec3(float(v[0]),
                         float(v[1]) - dz
                         if outer(float(v[0])) and float(v[1]) >= y_floor
                         else float(v[1]),
                         float(v[2]) if len(v) >= 3 else 0.0)
                    for v in vertices
                ]
        elif kind in ("TEXT", "MTEXT"):
            layer = entity.dxf.layer
            if not (layer.startswith("G-ANNO-TEXT")
                    or layer.startswith("G-ANNO-DIMS")):
                return
            insert = entity.dxf.insert
            x, y = float(insert.x), float(insert.y)
            if outer(x) and y >= y_floor:
                entity.dxf.insert = (x, y - dz, 0)
        elif kind == "HATCH" and entity.dxf.layer == "G-ANNO-DIMS":
            for path in entity.paths:
                vertices = getattr(path, "vertices", None)
                if not vertices:
                    continue
                path.vertices = [
                    Vec3(float(v[0]),
                         float(v[1]) - dz
                         if outer(float(v[0])) and float(v[1]) >= y_floor
                         else float(v[1]),
                         float(v[2]) if len(v) >= 3 else 0.0)
                    for v in vertices
                ]
    except Exception:
        return


def lower_outer_shoulders(dxf_path: Path, section_number: int,
                          index_path: Path | None = None) -> dict:
    """Remove/lower the outer vertical face/grada (red mark)."""
    doc = ezdxf.readfile(str(dxf_path))
    msp = doc.modelspace()
    y0 = -(section_number - 1) * SECTION_SPACING
    top = _top_in_band(msp, y0, -50.0, 50.0)
    if top is None:
        raise ValueError("no se encontro el tope de la seccion")
    faces = _face_candidates(msp, y0, top)
    outer_faces = [f for f in faces if abs(f["x"]) >= 3.0]
    inner_left = max((f for f in outer_faces if f["x"] < 0.0),
                     key=lambda f: f["x"], default=None)
    inner_right = min((f for f in outer_faces if f["x"] > 0.0),
                      key=lambda f: f["x"], default=None)
    edited = []
    for side, face in (("left", inner_left), ("right", inner_right)):
        if face is None:
            continue
        xf = face["x"]
        if side == "left":
            def outer(x, xf=xf):
                return x < xf + 1e-3
            band = (xf + 0.05, xf + 0.50)
            acera_band = (-60.0, xf - 0.05)
        else:
            def outer(x, xf=xf):
                return x > xf - 1e-3
            band = (xf - 0.50, xf - 0.05)
            acera_band = (xf + 0.05, 60.0)
        calzada_top = _top_in_band(msp, y0, band[0], band[1])
        if calzada_top is None:
            continue
        acera_top = _top_in_band(msp, y0, acera_band[0], acera_band[1])
        if acera_top is None:
            acera_top = face["top"]
        dz = acera_top - calzada_top
        if dz < 0.02 or dz > 0.60:
            continue
        for entity in list(msp.query("LINE")):
            if entity.dxf.layer not in (TOP_LAYER, "C-ROAD", FILL_LAYER):
                continue
            (x1, y1), (x2, y2) = _line_points(entity)
            if abs(x2 - x1) > 1e-3:
                continue
            x = (x1 + x2) / 2.0
            upper = max(y1, y2)
            lower = min(y1, y2)
            top_face = (upper >= calzada_top - 0.05
                        and lower <= calzada_top + 0.02)
            fill_face = (upper <= calzada_top + 0.05
                         and lower >= calzada_top - 0.35)
            if abs(x - xf) <= 0.20 and (top_face or fill_face):
                msp.delete_entity(entity)
        for entity in list(msp):
            _shift_entity(entity, outer, dz, calzada_top + 0.02)
        for entity in list(msp.query("LINE")):
            if entity.dxf.layer != TOP_LAYER:
                continue
            (x1, y1), (x2, y2) = _line_points(entity)
            if abs(x2 - x1) > 1e-3:
                continue
            x = (x1 + x2) / 2.0
            upper = max(y1, y2)
            lower = min(y1, y2)
            if (outer(x) and upper <= acera_top + 0.05
                    and lower >= calzada_top - 0.35):
                msp.delete_entity(entity)
        for entity in list(msp.query("LINE")):
            if entity.dxf.layer not in (TOP_LAYER, "C-ROAD", FILL_LAYER):
                continue
            (x1, y1), (x2, y2) = _line_points(entity)
            if abs(x2 - x1) > 1e-3:
                continue
            x = (x1 + x2) / 2.0
            lower = min(y1, y2)
            upper = max(y1, y2)
            if (abs(x - xf) <= 0.25 and -0.6 <= lower <= 0.15
                    and -0.6 <= upper <= 0.15):
                msp.delete_entity(entity)
        for entity in list(msp.query("LINE")):
            if entity.dxf.layer not in (TOP_LAYER, "C-ROAD", FILL_LAYER):
                continue
            (x1, y1), (x2, y2) = _line_points(entity)
            if abs(x2 - x1) > 1e-3:
                continue
            x = (x1 + x2) / 2.0
            upper = max(y1, y2)
            lower = min(y1, y2)
            if (abs(x - xf) <= 0.2 and upper >= face["top"] - 0.02
                    and lower <= calzada_top + 0.02):
                msp.delete_entity(entity)
        edited.append({"side": side, "dz": round(float(dz), 4),
                       "calzada_top": round(float(calzada_top), 4),
                       "acera_top": round(float(acera_top), 4),
                       "face_x": round(float(xf), 3)})
    tmp = dxf_path.with_name(dxf_path.name + ".tmp")
    try:
        doc.saveas(str(tmp))
        os.replace(tmp, dxf_path)
    except Exception:
        if tmp.exists():
            tmp.unlink()
        raise
    return {"section": section_number, "edited": edited}


def align_outer_to_line(dxf_path: Path, section_number: int,
                        target_top: float | None = None,
                        tolerance: float = 0.02) -> dict:
    """Align the outer acera/bordillo to a target top, calzada fixed.

    ``target_top=None`` uses the calzada top as datum (raise or lower the
    outer).  A numeric target (the reference top line / purple mark) moves
    only the outer; the calzada band is never touched.
    """
    doc = ezdxf.readfile(str(dxf_path))
    msp = doc.modelspace()
    y0 = -(section_number - 1) * SECTION_SPACING
    top = _top_in_band(msp, y0, -50.0, 50.0)
    if top is None:
        raise ValueError("no se encontro el tope de la seccion")
    faces = _face_candidates(msp, y0, top)
    outer_faces = [f for f in faces if abs(f["x"]) >= 3.0]
    inner_left = max((f for f in outer_faces if f["x"] < 0.0),
                     key=lambda f: f["x"], default=None)
    inner_right = min((f for f in outer_faces if f["x"] > 0.0),
                      key=lambda f: f["x"], default=None)
    edited = []
    for side, face in (("left", inner_left), ("right", inner_right)):
        if face is None:
            continue
        xf = face["x"]
        if side == "left":
            def outer(x, xf=xf):
                return x < xf + 1e-3
            band = (xf + 0.05, xf + 0.50)
            acera_band = (-60.0, xf - 0.05)
        else:
            def outer(x, xf=xf):
                return x > xf - 1e-3
            band = (xf - 0.50, xf - 0.05)
            acera_band = (xf + 0.05, 60.0)
        calzada_top = _top_in_band(msp, y0, band[0], band[1])
        if calzada_top is None:
            continue
        acera_top = _top_in_band(msp, y0, acera_band[0], acera_band[1])
        if acera_top is None:
            acera_top = face["top"]
        target = calzada_top if target_top is None else float(target_top)
        dz = acera_top - target
        if abs(dz) < tolerance or abs(dz) > 0.60:
            continue
        for entity in list(msp.query("LINE")):
            if entity.dxf.layer not in (TOP_LAYER, "C-ROAD", FILL_LAYER):
                continue
            (x1, y1), (x2, y2) = _line_points(entity)
            if abs(x2 - x1) > 1e-3:
                continue
            x = (x1 + x2) / 2.0
            upper = max(y1, y2)
            lower = min(y1, y2)
            top_face = (upper >= calzada_top - 0.05
                        and lower <= calzada_top + 0.02)
            fill_face = (upper <= calzada_top + 0.05
                         and lower >= calzada_top - 0.35)
            if abs(x - xf) <= 0.20 and (top_face or fill_face):
                msp.delete_entity(entity)
        y_floor = min(acera_top, target) + 0.02
        for entity in list(msp):
            _shift_entity(entity, outer, dz, y_floor)
        for entity in list(msp.query("LINE")):
            if entity.dxf.layer != TOP_LAYER:
                continue
            (x1, y1), (x2, y2) = _line_points(entity)
            if abs(x2 - x1) > 1e-3:
                continue
            x = (x1 + x2) / 2.0
            upper = max(y1, y2)
            lower = min(y1, y2)
            if (outer(x) and upper <= max(acera_top, target) + 0.05
                    and lower >= min(acera_top, target) - 0.35):
                msp.delete_entity(entity)
        edited.append({"side": side, "dz": round(float(dz), 4),
                       "calzada_top": round(float(calzada_top), 4),
                       "acera_top": round(float(acera_top), 4),
                       "target": round(float(target), 4),
                       "face_x": round(float(xf), 3)})
    tmp = dxf_path.with_name(dxf_path.name + ".tmp")
    try:
        doc.saveas(str(tmp))
        os.replace(tmp, dxf_path)
    except Exception:
        if tmp.exists():
            tmp.unlink()
        raise
    return {"section": section_number, "edited": edited}


def attach_reference_symbols(dxf_path: Path, section_number: int,
                             reference_dxf: Path,
                             index_path: Path) -> dict:
    """Add the missing reference blocks inside one section (green mark).

    The Revit sheets draw some elements (for example the LOSA PODOTACTIL
    band and slab) as blocks inserted inside the section frame.  The
    sections index keeps only standalone lines and hatches, so those blocks
    never reach the delivery.  This copies them for one section, in the
    delivery's section coordinates (meters, axis at x=0).
    """
    import json

    from ezdxf import bbox

    from epy_dynamo._autonomy import appearance

    payload = json.loads(Path(index_path).read_text(encoding="utf-8-sig"))
    section = next((item for item in payload.get("sections") or []
                    if int(item.get("number") or 0) == section_number), None)
    if section is None:
        raise ValueError(f"la seccion {section_number} no esta en el indice")
    xc, zc = (float(value) for value in section["anchor"])
    frame = [float(value) for value in section.get("frame") or []]
    if len(frame) != 4:
        raise ValueError("la seccion no trae frame")
    y0 = -(section_number - 1) * SECTION_SPACING

    ref = ezdxf.readfile(str(reference_dxf))
    doc = ezdxf.readfile(str(dxf_path))
    msp = doc.modelspace()

    def local(x, y):
        return (float(x) - xc) / 1000.0, (float(y) - zc) / 1000.0

    def flatten(insert, depth=0):
        result = []
        if depth > 4:
            return result
        try:
            children = list(insert.virtual_entities())
        except Exception:
            return result
        for child in children:
            if child.dxftype() == "INSERT":
                result.extend(flatten(child, depth + 1))
            else:
                result.append(child)
        return result

    added = {"inserts": 0, "lines": 0, "hatches": 0, "skipped": 0}
    for insert in ref.modelspace().query("INSERT"):
        try:
            layer = str(insert.dxf.layer)
        except Exception:
            continue
        if layer.startswith("G-ANNO") or layer == "Defpoints":
            continue
        ext = bbox.extents([insert])
        if not ext.has_data:
            continue
        center = ext.center
        if not (frame[0] <= center.x <= frame[1]):
            continue
        if not (frame[2] <= center.y <= frame[3]):
            continue
        x_lo, z_lo = local(ext.extmin.x, ext.extmin.y)
        x_hi, z_hi = local(ext.extmax.x, ext.extmax.y)
        z_lo += y0
        z_hi += y0
        children = flatten(insert)
        patterns = set()
        for child in children:
            if child.dxftype() != "HATCH":
                continue
            try:
                patterns.add(str(child.dxf.pattern_name).upper())
            except Exception:
                continue
        present = False
        if patterns:
            found = set()
            for candidate in msp.query("HATCH"):
                if candidate.dxf.layer != layer:
                    continue
                ext2 = bbox.extents([candidate])
                if not ext2.has_data:
                    continue
                center2 = ext2.center
                if not (x_lo - 0.3 <= center2.x <= x_hi + 0.3):
                    continue
                if not (z_lo - 0.3 <= center2.y <= z_hi + 0.3):
                    continue
                try:
                    found.add(str(candidate.dxf.pattern_name).upper())
                except Exception:
                    continue
            present = patterns.issubset(found)
        else:
            for candidate in msp.query("LINE"):
                if candidate.dxf.layer != layer:
                    continue
                x1 = float(candidate.dxf.start.x)
                z1 = float(candidate.dxf.start.y)
                x2 = float(candidate.dxf.end.x)
                z2 = float(candidate.dxf.end.y)
                if (x_lo - 0.3 <= min(x1, x2)
                        and max(x1, x2) <= x_hi + 0.3
                        and z_lo - 0.3 <= min(z1, z2)
                        and max(z1, z2) <= z_hi + 0.3):
                    present = True
                    break
        if present:
            added["skipped"] += 1
            continue
        color = 256
        with contextlib.suppress(Exception):
            color = int(doc.layers.get(layer).color)
        for child in flatten(insert):
            kind = child.dxftype()
            try:
                child_layer = str(child.dxf.layer)
            except Exception:
                child_layer = layer
            if child_layer in ("0", ""):
                child_layer = layer
            if child_layer.startswith("G-ANNO") or child_layer == "Defpoints":
                continue
            if kind == "LINE":
                ax, az = local(child.dxf.start.x, child.dxf.start.y)
                bx, bz = local(child.dxf.end.x, child.dxf.end.y)
                msp.add_line((ax, az + y0), (bx, bz + y0),
                             dxfattribs={"layer": child_layer,
                                         "color": 256, "lineweight": -1})
                added["lines"] += 1
            elif kind == "LWPOLYLINE":
                points = [(float(point[0]), float(point[1]))
                          for point in child.get_points("xy")]
                pairs = list(zip(points, points[1:], strict=False))
                if child.closed and len(points) > 2:
                    pairs.append((points[-1], points[0]))
                for (x1, z1), (x2, z2) in pairs:
                    ax, az = local(x1, z1)
                    bx, bz = local(x2, z2)
                    msp.add_line((ax, az + y0), (bx, bz + y0),
                                 dxfattribs={"layer": child_layer,
                                             "color": 256, "lineweight": -1})
                    added["lines"] += 1
            elif kind == "HATCH":
                loops = appearance._hatch_loops(child, xc, zc)
                if not loops:
                    continue
                try:
                    pattern = str(child.dxf.pattern_name)
                except Exception:
                    pattern = ""
                solid = pattern.upper() == "SOLID" or child.pattern is None
                hatch = msp.add_hatch(
                    color=color,
                    dxfattribs={"layer": child_layer, "lineweight": 18})
                if solid:
                    hatch.set_solid_fill(color=color)
                else:
                    definition = []
                    try:
                        for line in child.pattern.lines:
                            data = line.as_list()
                            base = local(data[1][0], data[1][1])
                            definition.append([
                                float(data[0]),
                                [base[0], base[1] + y0],
                                [float(data[2][0]) / 1000.0,
                                 float(data[2][1]) / 1000.0],
                                [float(value) / 1000.0
                                 for value in data[3]],
                            ])
                    except Exception:
                        definition = []
                    try:
                        hatch.set_pattern_fill(
                            pattern or "ANSI31", color=color,
                            angle=float(child.dxf.get("pattern_angle",
                                                      0.0)),
                            scale=float(child.dxf.get("pattern_scale",
                                                      1.0)),
                            definition=definition)
                    except Exception:
                        hatch.set_solid_fill(color=color)
                for loop in loops:
                    points = [(float(x), float(z) + y0) for x, z in loop]
                    if len(points) >= 3:
                        hatch.paths.add_polyline_path(points,
                                                      is_closed=True)
                added["hatches"] += 1
            elif kind == "SOLID":
                try:
                    corners = [child.dxf.vtx0, child.dxf.vtx1,
                               child.dxf.vtx3, child.dxf.vtx2]
                except Exception:
                    continue
                points = [local(point[0], point[1]) for point in corners]
                hatch = msp.add_hatch(
                    color=color,
                    dxfattribs={"layer": child_layer, "lineweight": 18})
                hatch.set_solid_fill(color=color)
                hatch.paths.add_polyline_path(
                    [(x, z + y0) for x, z in points], is_closed=True)
                added["hatches"] += 1
        added["inserts"] += 1
    if not added["inserts"]:
        note = ("los simbolos ya estaban" if added["skipped"]
                else "no hay bloques de referencia en la seccion")
        return {"section": section_number, **added, "note": note}
    tmp = dxf_path.with_name(dxf_path.name + ".tmp")
    try:
        doc.saveas(str(tmp))
        os.replace(tmp, dxf_path)
    except Exception:
        if tmp.exists():
            tmp.unlink()
        raise
    return {"section": section_number, **added}


def attach_reference_blocks(dxf_path: Path, section_number: int,
                            reference_dxf: Path,
                            index_path: Path) -> dict:
    """Insert the reference blocks of one section into the delivery as blocks.

    Copying the blocks (instead of exploding them) keeps every boundary
    path flag, pattern and draw order, so the delivery renders the same
    curb / losa details as the Revit sheet.  The blocks are in absolute
    millimeters with base point 0; the delivery insert uses 0.001 scale and
    the section's local offset.
    """
    import json

    from ezdxf import bbox

    payload = json.loads(Path(index_path).read_text(encoding="utf-8-sig"))
    section = next((item for item in payload.get("sections") or []
                    if int(item.get("number") or 0) == section_number), None)
    if section is None:
        raise ValueError(f"la seccion {section_number} no esta en el indice")
    xc, zc = (float(value) for value in section["anchor"])
    frame = [float(value) for value in section.get("frame") or []]
    if len(frame) != 4:
        raise ValueError("la seccion no trae frame")
    y0 = -(section_number - 1) * SECTION_SPACING

    ref = ezdxf.readfile(str(reference_dxf))
    doc = ezdxf.readfile(str(dxf_path))
    msp = doc.modelspace()

    copied: set[str] = set()

    def copy_block(name: str, depth: int = 0) -> str | None:
        if depth > 4:
            return None
        new_name = name + " [epy]"
        if new_name in copied or new_name in doc.blocks:
            copied.add(new_name)
            return new_name
        source = ref.blocks.get(name)
        if source is None:
            return None
        block = doc.blocks.new(name=new_name,
                               base_point=(0.0, 0.0, 0.0))
        for child in source:
            try:
                if child.dxftype() == "INSERT":
                    nested = copy_block(str(child.dxf.name), depth + 1)
                    if nested is None:
                        continue
                    copy = child.copy()
                    copy.dxf.name = nested
                else:
                    copy = child.copy()
                block.add_entity(copy)
            except Exception:
                continue
        copied.add(new_name)
        return new_name

    added = {"inserts": 0, "skipped": 0}
    for insert in ref.modelspace().query("INSERT"):
        try:
            layer = str(insert.dxf.layer)
        except Exception:
            continue
        if layer.startswith("G-ANNO") or layer == "Defpoints":
            continue
        ext = bbox.extents([insert])
        if not ext.has_data:
            continue
        center = ext.center
        if not (frame[0] <= center.x <= frame[1]):
            continue
        if not (frame[2] <= center.y <= frame[3]):
            continue
        new_name = copy_block(str(insert.dxf.name))
        if new_name is None:
            continue
        px = (float(insert.dxf.insert.x) - xc) / 1000.0
        py = (float(insert.dxf.insert.y) - zc) / 1000.0 + y0
        present = False
        for existing in msp.query("INSERT"):
            if str(existing.dxf.name) != new_name:
                continue
            try:
                ex = float(existing.dxf.insert.x)
                ez = float(existing.dxf.insert.y)
            except Exception:
                continue
            if abs(ex - px) < 0.01 and abs(ez - py) < 0.01:
                present = True
                break
        if present:
            added["skipped"] += 1
            continue
        blockref = msp.add_blockref(
            new_name, (px, py), dxfattribs={"layer": layer})
        blockref.dxf.xscale = 0.001
        blockref.dxf.yscale = 0.001
        blockref.dxf.zscale = 0.001
        added["inserts"] += 1
    if not added["inserts"]:
        note = ("los bloques ya estaban" if added["skipped"]
                else "no hay bloques de referencia en la seccion")
        return {"section": section_number, **added, "note": note}
    tmp = dxf_path.with_name(dxf_path.name + ".tmp")
    try:
        doc.saveas(str(tmp))
        os.replace(tmp, dxf_path)
    except Exception:
        if tmp.exists():
            tmp.unlink()
        raise
    return {"section": section_number, **added}


def apply_review_details(index_path: Path, reference_dir: Path,
                         dxf_path: Path) -> dict:
    """Apply the reviewed section details to a freshly written delivery DXF.

    Two corrections are part of the reviewed state and must survive every
    regeneration: the reference C-ROAD blocks (losa podotactil band/slab)
    and the removal of the red SOLID hatch that came as an error from the
    Revit model.
    """
    import json

    import ezdxf

    payload = json.loads(Path(index_path).read_text(encoding="utf-8-sig"))
    sections = payload.get("sections") or []
    references: dict[str, Path | None] = {}
    attached: list[dict] = []
    for section in sections:
        try:
            number = int(section.get("number") or 0)
            sheet = str(section.get("sheet") or "")
        except Exception:
            continue
        if number <= 0 or not sheet:
            continue
        if sheet not in references:
            references[sheet] = next(
                Path(reference_dir).rglob(sheet + ".dxf"), None)
        reference = references[sheet]
        if reference is None:
            continue
        try:
            attached.append(attach_reference_blocks(
                Path(dxf_path), number, reference, Path(index_path)))
        except Exception as exc:
            attached.append({"section": number,
                             "error": f"{type(exc).__name__}: {exc}"})
    doc = ezdxf.readfile(str(dxf_path))
    msp = doc.modelspace()
    removed = 0
    for entity in list(msp.query("HATCH")):
        try:
            color = int(entity.dxf.get("color", 256))
        except Exception:
            continue
        if color == 10:
            msp.delete_entity(entity)
            removed += 1
    bold = 0
    try:
        if "EPYBOLD" not in doc.styles:
            doc.styles.new("EPYBOLD", dxfattribs={"font": "arialbd.ttf"})
        for entity in msp.query("TEXT MTEXT"):
            try:
                if str(entity.dxf.get("layer")) != "G-ANNO-TEXT":
                    continue
                entity.dxf.style = "EPYBOLD"
                bold += 1
            except Exception:
                continue
    except Exception:
        pass
    notes = 0
    note_texts = {"VER C-501 PARA", "LA ESTRUCTURA", "PERMEABLE"}
    for entity in list(msp.query("TEXT MTEXT")):
        try:
            text = str(entity.dxf.text if entity.dxftype() == "TEXT"
                       else entity.text).strip().upper()
        except Exception:
            continue
        if text in note_texts:
            msp.delete_entity(entity)
            notes += 1
    if removed or bold or notes:
        doc.saveas(str(dxf_path))
    return {"sections": len(attached), "red_removed": removed,
            "bold_texts": bold, "notes_removed": notes,
            "details": attached}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dxf", required=True)
    parser.add_argument("--section", type=int, required=True)
    parser.add_argument("--index")
    parser.add_argument("--reference")
    parser.add_argument("--reference-dxf")
    parser.add_argument("--out-images")
    parser.add_argument("--symbols", action="store_true")
    parser.add_argument("--remove-face", action="store_true")
    args = parser.parse_args(argv)
    dxf = Path(args.dxf)
    backup = dxf.with_suffix(
        dxf.suffix + f".before_section{args.section}.bak")
    if not backup.exists():
        shutil.copy2(dxf, backup)
    if args.symbols and args.reference_dxf and args.index:
        symbols = attach_reference_symbols(
            dxf, args.section, Path(args.reference_dxf),
            Path(args.index))
        print({"symbols": symbols})
    if args.remove_face:
        result = lower_outer_shoulders(dxf, args.section)
        print(result)
    else:
        print({"section": args.section, "edited": []})
    if args.index and args.reference and args.out_images:
        from epy_dynamo._autonomy import appearance_render

        rendered = appearance_render.render_validation_images(
            Path(args.index), dxf, Path(args.reference),
            Path(args.out_images), numbers=[args.section])
        print({"images": rendered})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

