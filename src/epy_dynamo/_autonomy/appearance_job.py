"""Rebuild the delivery DXF with the reference sheet appearance."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from epy_dynamo._autonomy import appearance, section_edit, terrain
from epy_dynamo._core._config import open_config

STAGE = "secciones"
DELIVERABLES = (
    "30_ModeloFisico/SECCIONES_REALES_ENTREGA.dxf",
    "30_ModeloFisico/.work/sections_index.epyx",
    "30_ModeloFisico/.work/civil_native.epyx",
    "30_ModeloFisico/.work/axis_crown.epyx",
    "30_ModeloFisico/.work/corridor_acceptance.epyx",
    "30_ModeloFisico/.work/structure_coverage.epyx",
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha256(path: Path) -> str:
    import hashlib

    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


MATERIAL_LAYERS = {"A-DETL-GENF", "A-DETL-THIN", "C-ROAD"}


def _add_subgrade(dxf_path: Path) -> int:
    """Add the subgrade band under each section (M4)."""
    import ezdxf
    from ezdxf.bbox import extents

    doc = ezdxf.readfile(str(dxf_path))
    modelspace = doc.modelspace()
    buckets: dict[int, list] = {}
    for hatch in modelspace.query("HATCH"):
        if hatch.dxf.layer not in MATERIAL_LAYERS:
            continue
        box = extents([hatch])
        if not box.has_data:
            continue
        section = int(round(-float(box.center.y) / 30.0))
        buckets.setdefault(section, []).append(box)
    for boxes in buckets.values():
        xmin = min(float(b.extmin.x) for b in boxes)
        xmax = max(float(b.extmax.x) for b in boxes)
        ymin = min(float(b.extmin.y) for b in boxes)
        points = [(xmin, ymin - 0.5), (xmax, ymin - 0.5),
                  (xmax, ymin), (xmin, ymin)]
        hatch = modelspace.add_hatch(
            color=8, dxfattribs={"layer": "C-TOPO-PATT", "lineweight": 100})
        hatch.set_solid_fill(color=8)
        hatch.paths.add_polyline_path(points, is_closed=True)
        modelspace.add_line(
            (xmin, ymin - 0.5), (xmax, ymin - 0.5),
            dxfattribs={"layer": "C-TOPO-HDLN", "lineweight": 18})
    doc.saveas(str(dxf_path))
    return len(buckets)


def _root(config) -> Path:
    root = Path(str(config.project.root or ""))
    if not root.is_absolute():
        root = config.config_path.parent / root
    return root


def _update_state(root: Path, files: list[Path]) -> None:
    path = root / ".epy_autonomy" / "state.json"
    state = {}
    if path.exists():
        try:
            state = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            state = {}
    existing = [str(item) for item in files if item.exists()]
    state[STAGE] = {
        "delivered": existing,
        "sha256": {item: _sha256(Path(item)) for item in existing},
        "integrated": False,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=1, ensure_ascii=False),
                    encoding="utf-8")


def apply_appearance(config_path: str | Path, render: bool = True,
                     force: bool = False,
                     topografia: bool | None = None) -> dict:
    """Regenerate the delivery DXF/index with the Revit sheet appearance."""
    config = open_config(config_path)
    if topografia is None:
        topografia = bool(getattr(config.stages, "topografia", False))
    root = _root(config)
    model = root / "30_ModeloFisico"
    work = model / ".work"
    reference_dir = root / "60_Dibujo" / "referencia"
    index_path = work / "sections_index.epyx"
    out_dxf = model / "SECCIONES_REALES_ENTREGA.dxf"
    report_path = work / "appearance.epyx"
    comparison = model / "comparacion" / "COMPARACION_APARIENCIA.pdf"
    sheets_pdf = model / "PLANOS_SECCIONES.pdf"
    if not reference_dir.exists():
        return {
            "ok": False,
            "error": f"no existe la carpeta de referencia: {reference_dir}",
        }
    work.mkdir(parents=True, exist_ok=True)
    model.mkdir(parents=True, exist_ok=True)
    warnings: list[str] = []
    with tempfile.TemporaryDirectory(prefix="epy_dynamo_appearance_") as tmp:
        backup = Path(tmp)
        old_index = None
        if index_path.exists():
            shutil.copy2(index_path, backup / index_path.name)
            old_index = json.loads(index_path.read_text(encoding="utf-8-sig"))
        if out_dxf.exists():
            shutil.copy2(out_dxf, backup / out_dxf.name)
        new_index = backup / index_path.name
        new_dxf = backup / out_dxf.name
        review = None
        try:
            terrain.index_sections(reference_dir, new_index)
            surface = terrain.apply_surface(new_index) if topografia else None
            payload = json.loads(new_index.read_text(encoding="utf-8-sig"))
            written = terrain.write_real_sections(new_index, None, new_dxf)
            review = section_edit.apply_review_details(
                new_index, reference_dir, new_dxf)
        except Exception as exc:  # noqa: BLE001 - reported to the caller
            return {"ok": False,
                    "error": f"{type(exc).__name__}: {exc}"}
        index_before = (appearance.index_geometry_fingerprint(old_index)
                        if old_index is not None else None)
        index_after = appearance.index_geometry_fingerprint(payload)
        index_shape = None
        if old_index is not None:
            index_shape = appearance.index_shape_match(old_index, payload)
            if not force and not index_shape["matched"]:
                return {"ok": False,
                        "error": "el índice cambió la forma; no se reemplaza",
                        "index_shape": index_shape,
                        "index_before": index_before,
                        "index_after": index_after}
        before = None
        if out_dxf.exists():
            try:
                before = appearance.geometry_fingerprint(out_dxf)
            except Exception as exc:  # noqa: BLE001 - old file is evidence
                warnings.append(
                    f"no se pudo medir el DXF anterior: {exc}")
        after = appearance.geometry_fingerprint(new_dxf)
        dxf_shape = None
        if out_dxf.exists():
            dxf_shape = appearance.geometry_shape_match(out_dxf, new_dxf)
            if not force and not dxf_shape["matched"]:
                return {"ok": False,
                        "error": "el DXF cambió la forma; no se reemplaza",
                        "dxf_shape": dxf_shape,
                        "before": before, "after": after}
        datum_shifts = {}
        if old_index is not None:
            old_by = {int(s["number"]): s for s in old_index["sections"]}
            new_by = {int(s["number"]): s for s in payload["sections"]}
            for number in sorted(new_by):
                if number not in old_by:
                    continue
                dx = (float(new_by[number]["anchor"][0])
                      - float(old_by[number]["anchor"][0]))
                dz = (float(new_by[number]["anchor"][1])
                      - float(old_by[number]["anchor"][1]))
                if abs(dx) > 1e-9 or abs(dz) > 1e-9:
                    datum_shifts[number] = [round(dx, 4), round(dz, 4)]
        os.replace(new_index, index_path)
        os.replace(new_dxf, out_dxf)
    try:
        import ezdxf

        summary = appearance.summarize(ezdxf.readfile(str(out_dxf)))
    except Exception as exc:  # noqa: BLE001 - report is best effort
        summary = {"error": f"{type(exc).__name__}: {exc}"}
    pdf_path = None
    sheets_path = None
    if render:
        try:
            from epy_dynamo._autonomy import appearance_render

            pdf_path = appearance_render.render_comparison_pdf(
                index_path, out_dxf, reference_dir, comparison)
            sheets_path = appearance_render.render_sheets_pdf(
                index_path, out_dxf, sheets_pdf)
        except Exception as exc:  # noqa: BLE001 - rendering is evidence only
            warnings.append(
                f"no se pudieron renderizar los PDF de apariencia: {exc}")
    if topografia and out_dxf.is_file():
        try:
            _add_subgrade(out_dxf)
        except Exception as exc:  # noqa: BLE001 - evidence only
            warnings.append(f"no se pudo anadir la subrasante: {exc}")
    files = [root / item for item in DELIVERABLES]
    _update_state(root, files)
    report = {
        "stage": STAGE,
        "generated_at": _now(),
        "topografia": topografia,
        "surface": surface,
        "index": str(index_path),
        "dxf": str(out_dxf),
        "geometry_before": before,
        "geometry_after": after,
        "geometry_absolute_changed": (before is not None
                                      and before["sha256"]
                                      != after["sha256"]),
        "index_fingerprint": index_after,
        "index_fingerprint_before": index_before,
        "index_shape": index_shape,
        "dxf_shape": dxf_shape,
        "datum_shifts": datum_shifts,
        "written": written,
        "review": review,
        "summary": summary,
        "comparison_pdf": str(pdf_path) if pdf_path is not None else None,
        "sheets_pdf": str(sheets_path) if sheets_path is not None else None,
        "kepy": None,
        "warnings": warnings,
    }
    report_path.write_text(
        json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    version = None
    try:
        from epy_dynamo._autonomy.versioning import ProjectVersions

        snapshot_files = [str(root / item) for item in DELIVERABLES]
        if pdf_path is not None:
            snapshot_files.append(str(pdf_path))
        if sheets_path is not None:
            snapshot_files.append(str(sheets_path))
        snapshot_files.append(str(report_path))
        version = ProjectVersions(root).snapshot(STAGE, snapshot_files)
    except Exception as exc:  # noqa: BLE001 - versioning is best effort
        warnings.append(f"no se pudo guardar el snapshot kepy: {exc}")
        report["warnings"] = warnings
        report_path.write_text(
            json.dumps(report, indent=1, ensure_ascii=False),
            encoding="utf-8")
    return {"ok": True, **report, "kepy": version}
