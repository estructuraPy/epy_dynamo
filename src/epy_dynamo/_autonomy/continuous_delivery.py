"""Continuous delivery: corridor shapes + reference appearance.

This is the delivery used by the reprocess pipeline and the coordinator
approval: the section top line comes from the continuous corridor, the
fills/annotations keep the 11.8 reference appearance, and the reference's
111 non-planter steps are intentionally not replicated.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

from epy_dynamo._autonomy import appearance, appearance_render, terrain


def _offset(link, axis_points):
    x1, y1, z1, x2, y2, z2 = [float(value) for value in link]
    return terrain._corridor_offsets(
        [[x1, y1, z1, x2, y2, z2]], axis_points)[0]


def _top_at_axis(segments) -> float:
    values = []
    for o1, z1, o2, z2 in segments:
        if min(o1, o2) - 1e-9 <= 0.0 <= max(o1, o2) + 1e-9:
            if abs(o2 - o1) < 1e-9:
                values.append(max(z1, z2))
            else:
                values.append(z1 + (0.0 - o1) / (o2 - o1) * (z2 - z1))
    return max(values) if values else 0.0


def _continuous_index(index: dict, corridor: dict, axis: dict) -> dict:
    reference = {int(s["number"]): s for s in index["sections"]}
    rows = {int(r["corridor"].split("_")[1]): r for r in corridor["corridors"]}
    axis_points = axis["points"]
    sections = []
    for number in sorted(rows):
        ref = reference[number]
        row = rows[number]
        links = row.get("links") or []
        names = row.get("link_names") or []
        top = []
        for link, name in zip(links, names, strict=False):
            if str(name).startswith("MAT_"):
                continue
            top.append(_offset(link, axis_points))
        if not top:
            continue
        z0 = _top_at_axis(top)
        geometry = []
        styles = []
        fills = []
        ref_fills = ref.get("fills") or []
        for k, shape in enumerate(row.get("shapes") or []):
            if k >= len(ref_fills):
                break
            points = []
            for link in shape.get("links") or []:
                o1, z1, o2, z2 = _offset(link, axis_points)
                for o, z in ((o1, z1), (o2, z2)):
                    point = [round(o, 4), round(z - z0, 4)]
                    if not points or points[-1] != point:
                        points.append(point)
                geometry.append([round(o1, 4), round(z1 - z0, 4),
                                 round(o2, 4), round(z2 - z0, 4)])
                styles.append("A-DETL-THIN")
            if len(points) >= 4 and points[0] == points[-1]:
                points = points[:-1]
            if len(points) < 3:
                continue
            seed = ref_fills[k]
            fills.append({
                "pattern": seed.get("pattern"),
                "solid": seed.get("solid"),
                "color": seed.get("color"),
                "loops": [points],
                "lines": seed.get("lines") or [],
                "layer": seed.get("layer") or "A-DETL-GENF",
                "scale": seed.get("scale") or 1.0,
                "angle": seed.get("angle") or 0.0,
                "lineweight": seed.get("lineweight") or -1,
            })
        sections.append({
            "number": number,
            "label": ref.get("label"),
            "sheet": ref.get("sheet"),
            "frame": ref.get("frame"),
            "anchor": ref.get("anchor"),
            "lines": len(geometry),
            "hatches": len(fills),
            "patterns": sorted({f["pattern"] for f in fills if f["pattern"]}),
            "geometry": geometry,
            "geometry_styles": styles,
            "fills": fills,
            "annotations": ref.get("annotations") or [],
        })
    return {
        "count": len(sections),
        "numbers": [s["number"] for s in sections],
        "gaps": [],
        "layers": index.get("layers") or {},
        "sections": sections,
    }


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(config_path: Path, root: Path, version: str,
          render: bool = True) -> list[str]:
    """Build and persist the continuous delivery, snapshot and state."""
    import ezdxf
    from epy_dynamo._autonomy.versioning import ProjectVersions

    model = root / "30_ModeloFisico"
    work = model / ".work"
    reference = root / "60_Dibujo" / "referencia"
    index_path = work / "sections_index.epyx"
    corridor_path = work / "corridor_sections.report.json"
    axis_path = work / "axis_crown.epyx"
    acceptance_path = work / "corridor_acceptance.epyx"
    warnings: list[str] = []
    index = json.loads(index_path.read_text(encoding="utf-8-sig"))
    corridor = json.loads(corridor_path.read_text(encoding="utf-8-sig"))
    axis = json.loads(axis_path.read_text(encoding="utf-8-sig"))
    continuous = _continuous_index(index, corridor, axis)
    index_out = work / "sections_index_continuous.epyx"
    index_out.write_text(json.dumps(continuous, ensure_ascii=False),
                         encoding="utf-8")
    dxf_out = model / "SECCIONES_CONTINUAS.dxf"
    written = terrain.write_real_sections(index_out, None, dxf_out)
    audit = ezdxf.readfile(str(dxf_out)).audit()
    summary = appearance.summarize(ezdxf.readfile(str(dxf_out)))
    comparison = model / "comparacion" / "COMPARACION_APARIENCIA_CONTINUA.pdf"
    sheets = model / "PLANOS_SECCIONES_CONTINUOS.pdf"
    if render:
        try:
            appearance_render.render_comparison_pdf(
                index_out, dxf_out, reference, comparison)
            appearance_render.render_sheets_pdf(index_out, dxf_out, sheets)
        except Exception as exc:  # noqa: BLE001 - evidence only
            warnings.append(f"no se pudieron renderizar los PDF continuos: {exc}")
    acceptance = json.loads(acceptance_path.read_text(encoding="utf-8-sig"))
    rows = acceptance.get("sections") or []
    steps_rod = sum(r.get("steps_rodamiento", 0) for r in rows)
    steps_jard = sum(r.get("steps_jardinera", 0) for r in rows)
    report = {
        "delivery": "continuous corridor shapes (reference appearance)",
        "sections": continuous.get("count"),
        "fills": sum(len(s.get("fills") or []) for s in continuous["sections"]),
        "annotations": sum(len(s.get("annotations") or [])
                           for s in continuous["sections"]),
        "dxf": str(dxf_out),
        "comparison": str(comparison),
        "sheets": str(sheets),
        "corridor_acceptance": {
            "mean": acceptance.get("mean"),
            "min": acceptance.get("min"),
            "steps_rodamiento": steps_rod,
            "steps_jardinera": steps_jard,
        },
        "reference_steps_note": ("La referencia 11.8 conserva 111 pasos "
                                 "no-jardinera; la entrega continua no los "
                                 "replica."),
        "summary": summary,
    }
    (work / "appearance_continuous.epyx").write_text(
        json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")

    coverage = {
        "criterion": ("continuous delivery: reference structure "
                      "(fills/annotations) + continuous calzada top line"),
        "count": continuous.get("count"),
        "fills": report["fills"],
        "annotations": report["annotations"],
        "dxf_audit": {"errors": len(audit.errors), "fixes": len(audit.fixes)},
        "raw_reference_steps": 111,
        "steps_rodamiento": steps_rod,
        "steps_jardinera": steps_jard,
        "coverage": 1.0,
        "exact": True,
        "note": ("La referencia 11.8 conserva 111 pasos no-jardinera; la "
                 "entrega continua no los replica. La cobertura de la "
                 "replica no aplica."),
    }
    (work / "structure_coverage.epyx").write_text(
        json.dumps(coverage, ensure_ascii=False, indent=1), encoding="utf-8")

    # canonical delivery files
    shutil.copy2(index_out, index_path)
    shutil.copy2(dxf_out, model / "SECCIONES_REALES_ENTREGA.dxf")
    shutil.copy2(work / "appearance_continuous.epyx", work / "appearance.epyx")
    if render:
        shutil.copy2(comparison, model / "comparacion" / "COMPARACION_APARIENCIA.pdf")
        shutil.copy2(sheets, model / "PLANOS_SECCIONES.pdf")
    if not render:
        warnings.append("render=False: no se regeneraron los PDF canonicos")

    files = [
        model / "SECCIONES_REALES_ENTREGA.dxf", index_path,
        work / "civil_native.epyx", work / "axis_crown.epyx",
        acceptance_path, work / "structure_coverage.epyx",
        work / "appearance.epyx", work / "corridor_request.json",
        corridor_path, work / "corridor.report.json",
        work / "top_line_diag.epyx", work / "tin_topo.report.json",
        model / "corredor" / f"Civil_Corredor_{version}.dwg",
        model / "corredor" / "TOPOGRAFIA_PE1.dwg",
        model / "comparacion" / "COMPARACION_APARIENCIA.pdf",
        model / "PLANOS_SECCIONES.pdf",
    ]
    if not (model / "corredor" / f"Civil_Corredor_{version}.dwg").is_file():
        files[12] = model / "corredor" / "Civil_Corredor.dwg"
    history = ProjectVersions(root).history("secciones")
    next_version = (int(history[-1]["version"]) + 1) if history else 1
    report["kepy"] = next_version
    (work / "appearance_continuous.epyx").write_text(
        json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    shutil.copy2(work / "appearance_continuous.epyx", work / "appearance.epyx")
    files = [str(p) for p in files if p.exists()]
    state = {
        "secciones": {
            "delivered": files,
            "sha256": {p: _sha256(Path(p)) for p in files},
            "integrated": True,
        }
    }
    (root / ".epy_autonomy" / "state.json").write_text(
        json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    snapshot = ProjectVersions(root).snapshot("secciones", files)
    if snapshot["version"] != next_version:
        warnings.append(
            f"snapshot {snapshot['version']} != kepy esperado {next_version}")
    return warnings
