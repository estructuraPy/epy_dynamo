"""Reproceso rÃ¡pido y seguro al cambiar de modelo.

Un paquete nuevo (ZIP con ``dwg/``, ``pdf/`` y ``rvt/``) se procesa en una
sola operaciÃ³n:

- se inspecciona y versiona (nombre + SHA-256);
- se extrae en un Ã¡rea de *staging* versionada, nunca sobre la raÃ­z;
- se actualiza ``pipeline.epyson`` de forma atÃ³mica y se refrescan solo las
  hojas ``C-*.dwg`` que cambiaron (y sus DXF);
- se re-ejecutan las etapas cuyas entradas cambiaron (Ã­ndice, cobertura,
  modelo nativo, corredor, aceptaciÃ³n, apariencia, subrasante);
- se empaqueta una entrega Ãºnica (carpeta + ZIP, sin ``zepy.json``).

Un lock impide dos reprocesos simultÃ¡neos, un respaldo permite volver y un
estado con hashes permite que un segundo reproceso del mismo paquete sea
instantÃ¡neo.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shutil
import subprocess
import time
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from epy_dynamo._core._config import open_config

__all__ = [
    "ModelPackage",
    "ReprocessError",
    "ReprocessPlan",
    "apply_model_change",
    "inspect_package",
    "plan_model_change",
    "reprocess_model",
]

VERSION_RE = re.compile(r"(\d+)_(\d+)_(\d+)")
AUTONOMY = Path("_autonomy")
REFERENCE = Path("60_Dibujo") / "referencia"
MODEL_DIR = Path("30_ModeloFisico")
WORK = MODEL_DIR / ".work"
CORRIDOR_DIR = MODEL_DIR / "corredor"
DELIVERY = Path("90_Comunicaciones")
BACKUP = Path("_backup")
LOCK_NAME = "reprocess.lock"
STATE_NAME = "reprocess_state.json"
LOCK_MAX_AGE = 4 * 3600.0
MATERIAL_LAYERS = {"A-DETL-GENF", "A-DETL-THIN", "C-ROAD"}


class ReprocessError(RuntimeError):
    """El reproceso no puede continuar."""


@dataclass(frozen=True)
class ModelPackage:
    """Un paquete de modelo ya inspeccionado."""

    path: Path
    version: str
    sha256: str
    dwgs: dict[str, str] = field(default_factory=dict)
    pdf: str | None = None
    pdf_sha: str | None = None
    rvt: str | None = None
    rvt_sha: str | None = None


@dataclass
class ReprocessPlan:
    """QuÃ© hay que reprocesar y por quÃ©."""

    version: str
    package_sha: str
    changed_sheets: list[str] = field(default_factory=list)
    model_changed: bool = False
    pdf_changed: bool = False
    stages: list[str] = field(default_factory=list)
    noop: bool = False
    reason: str = ""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _sha_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _version_from_name(name: str) -> str:
    match = VERSION_RE.search(name)
    return "_".join(match.groups()) if match else ""


def inspect_package(path: str | Path) -> ModelPackage:
    """Leer el ZIP sin extraerlo: versiÃ³n, hashes y miembros."""
    package = Path(path)
    if not package.is_file():
        raise ReprocessError(f"no existe el paquete: {package}")
    dwgs: dict[str, str] = {}
    pdf = pdf_sha = None
    rvt = rvt_sha = None
    with zipfile.ZipFile(package) as archive:
        for item in archive.infolist():
            name = Path(item.filename).name
            if not name or item.is_dir():
                continue
            digest = hashlib.sha256()
            with archive.open(item) as handle:
                for chunk in iter(lambda: handle.read(1 << 20), b""):
                    digest.update(chunk)
            value = digest.hexdigest()
            if name.lower().endswith(".dwg") and name.upper().startswith("C-"):
                dwgs[name] = value
            elif name.lower().endswith(".pdf") and pdf is None:
                pdf, pdf_sha = name, value
            elif name.lower().endswith(".rvt") and rvt is None:
                rvt, rvt_sha = name, value
    return ModelPackage(
        path=package,
        version=_version_from_name(package.stem),
        sha256=_sha_file(package),
        dwgs=dwgs,
        pdf=pdf,
        pdf_sha=pdf_sha,
        rvt=rvt,
        rvt_sha=rvt_sha,
    )


def _reference_hashes(root: Path) -> dict[str, str]:
    folder = root / REFERENCE
    return {
        item.name: _sha_file(item)
        for item in sorted(folder.glob("C-*.dwg"))
        if item.is_file()
    }


def _read_state(root: Path) -> dict[str, Any]:
    path = root / AUTONOMY / STATE_NAME
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def plan_model_change(
    config_path: str | Path,
    package: ModelPackage | str | Path,
) -> ReprocessPlan:
    """Comparar el paquete con las referencias vivas y decidir las etapas."""
    if not isinstance(package, ModelPackage):
        package = inspect_package(package)
    config = open_config(config_path)
    root = Path(config.project.root)
    current = _reference_hashes(root)
    changed = [
        name for name, digest in sorted(package.dwgs.items())
        if current.get(name) != digest
    ]
    model_changed = False
    if package.rvt and config.project.model:
        model_path = Path(config.project.model)
        if not model_path.is_absolute():
            model_path = root / model_path
        model_changed = (
            not model_path.is_file()
            or package.rvt_sha != _sha_file(model_path)
        )
    pdf_changed = False
    if package.pdf and config.project.reference_pdf:
        pdf_path = Path(config.project.reference_pdf)
        if not pdf_path.is_absolute():
            pdf_path = root / pdf_path
        pdf_changed = (
            not pdf_path.is_file()
            or package.pdf_sha != _sha_file(pdf_path)
        )
    stages = ["input"]
    if changed or model_changed:
        stages += [
            "index", "coverage", "native", "corridor",
            "acceptance", "appearance", "delivery",
        ]
    else:
        stages += ["delivery"]
    state = _read_state(root)
    noop = state.get("package_sha256") == package.sha256
    return ReprocessPlan(
        version=package.version or "modelo",
        package_sha=package.sha256,
        changed_sheets=changed,
        model_changed=model_changed,
        pdf_changed=pdf_changed,
        stages=stages,
        noop=noop,
        reason=(
            "mismo paquete ya reprocesado" if noop else
            f"{len(changed)} hojas cambiadas" if changed else
            "modelo/PDF cambiado" if model_changed or pdf_changed else
            "sin cambios"
        ),
    )


def _lock(root: Path) -> Path:
    path = root / AUTONOMY / LOCK_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        handle = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        try:
            age = time.time() - path.stat().st_mtime
        except OSError:
            age = 0.0
        if age < LOCK_MAX_AGE:
            raise ReprocessError(
                f"ya hay un reproceso en curso ({path}); "
                "espera a que termine o borra el lock si estÃ¡ viejo"
            ) from None
        path.unlink(missing_ok=True)
        handle = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    os.write(handle, json.dumps({"pid": os.getpid(), "at": _now()}).encode())
    os.close(handle)
    return path


def _backup(root: Path, version: str) -> Path:
    target = root / BACKUP / f"reprocess_{version}_{int(time.time())}"
    target.mkdir(parents=True, exist_ok=True)
    for source in (
        root / "pipeline.epyson",
        root / MODEL_DIR / "axis.mesh.json",
        root / MODEL_DIR / "axis_points.json",
    ):
        if source.is_file():
            shutil.copy2(source, target / source.name)
    folder = root / REFERENCE
    for item in folder.glob("C-*.*"):
        if item.is_file():
            shutil.copy2(item, target / f"referencia_{item.name}")
    state = root / AUTONOMY / STATE_NAME
    if state.is_file():
        shutil.copy2(state, target / STATE_NAME)
    return target


def _extract_package(package: ModelPackage, staged: Path) -> dict[str, Path]:
    staged.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(package.path) as archive:
        archive.extractall(staged)
    zip_copy = staged / package.path.name
    if not zip_copy.is_file():
        shutil.copy2(package.path, zip_copy)
    pdf = next((staged.rglob(package.pdf)), None) if package.pdf else None
    rvt = next((staged.rglob(package.rvt)), None) if package.rvt else None
    return {
        "zip": zip_copy,
        "pdf": pdf or zip_copy,
        "rvt": rvt or zip_copy,
    }


def _convert_dxf(config, dwg: Path, dxf: Path) -> None:
    exe = Path(config.civil3d.exe)
    accore = exe.with_name("accoreconsole.exe")
    if not accore.is_file():
        raise ReprocessError(f"no existe accoreconsole: {accore}")
    script = dwg.with_suffix(".dxf.scr")
    script.write_text(
        '(setvar "FILEDIA" 0)\n'
        f'(command "_.DXFOUT" "{dxf.as_posix()}" "16")\n'
        '(command "_.QUIT" "_N")\n',
        encoding="ascii",
    )
    try:
        subprocess.run(
            [str(accore), "/i", str(dwg), "/s", str(script)],
            check=False, capture_output=True, timeout=180,
        )
    finally:
        script.unlink(missing_ok=True)
    if not dxf.is_file():
        raise ReprocessError(f"no se pudo convertir a DXF: {dwg.name}")


def _update_flat_reference(
    config, root: Path, package: ModelPackage, staged: Path,
) -> None:
    folder = root / REFERENCE
    folder.mkdir(parents=True, exist_ok=True)
    for name, digest in sorted(package.dwgs.items()):
        target = folder / name
        if target.is_file() and _sha_file(target) == digest:
            continue
        source = next(staged.rglob(name), None)
        if source is None:
            continue
        shutil.copy2(source, target)
        _convert_dxf(config, target, target.with_suffix(".dxf"))


def _write_config(config_path: Path, updates: dict[str, str]) -> None:
    document = json.loads(config_path.read_text(encoding="utf-8-sig"))
    document.setdefault("project", {}).update(updates)
    temporary = config_path.with_suffix(".epyson.tmp")
    temporary.write_text(
        json.dumps(document, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, config_path)


def _input_stage(
    config_path: Path, root: Path, package: ModelPackage,
) -> dict[str, Path]:
    config = open_config(config_path)
    staged = root / REFERENCE / "_inputs" / package.version
    files = _extract_package(package, staged)
    _update_flat_reference(config, root, package, staged)
    model = root / MODEL_DIR / (package.rvt or "modelo.rvt")
    if files["rvt"].is_file() and files["rvt"].suffix.lower() == ".rvt":
        model.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(files["rvt"], model)
    updates = {
        "reference_zip": files["zip"].relative_to(root).as_posix(),
        "reference_pdf": files["pdf"].relative_to(root).as_posix(),
    }
    if model.is_file():
        updates["model"] = model.relative_to(root).as_posix()
    _write_config(config_path, updates)
    return {"staged": staged, "model": model}


def _civil_corridor_base(root: Path) -> Path:
    for candidate in (
        root / CORRIDOR_DIR / "TOPOGRAFIA_PE1.dwg",
        root / CORRIDOR_DIR / "Civil_Corredor_Topo.dwg",
        root / CORRIDOR_DIR / "Civil_Corredor.dwg",
        root / WORK / "Civil_Corredor_Topo.dwg",
        root / "stages" / "03_tin" / "out" / "Civil3D_TIN.dwg",
    ):
        if candidate.is_file():
            return candidate
    raise ReprocessError(
        "no hay un dibujo Civil base para el corredor "
        "(Civil_Corredor_Topo.dwg o Civil3D_TIN.dwg)"
    )


def _civil_runner(root: Path) -> Path:
    for candidate in (
        root / "stages" / "03_tin" / "runners" / "civil3d" / "bin"
        / "Civil3DTinRunner.dll",
        root / "stages" / "03_tin" / "runners" / "civil3d"
        / "Civil3DTinRunner.dll",
    ):
        if candidate.is_file():
            return candidate
    raise ReprocessError("no estÃ¡ compilado Civil3DTinRunner.dll")


def _run_civil_corridor(
    config, root: Path, request: Path, extract: Path, version: str,
) -> Path:
    base = _civil_corridor_base(root)
    runner = _civil_runner(root)
    acad = Path(config.civil3d.exe)
    if not acad.is_file():
        raise ReprocessError(f"no existe Civil 3D: {acad}")
    target = root / CORRIDOR_DIR / f"Civil_Corredor_{version}.dwg"
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(base, target)
    script = root / WORK / f"corridor_{version}.scr"
    script.parent.mkdir(parents=True, exist_ok=True)
    clean = [
        '(setvar "SECURELOAD" 0)',
        '(setvar "FILEDIA" 0)',
        '(setvar "CMDDIA" 0)',
        f'(command "_.NETLOAD" "{runner.as_posix()}")',
    ]
    for kind in ("CORRIDOR", "PROFILE", "ALIGNMENT", "ASSEMBLY",
                 "SUBASSEMBLY"):
        clean.append(
            f'(if (ssget "X" (list (cons 0 "AECC_{kind}")))'
            f' (command "_.ERASE"'
            f' (ssget "X" (list (cons 0 "AECC_{kind}"))) ""))'
        )
    clean += [
        '(command "EPYCORRIDOR")',
        '(command "EPYEXTRACTCORRIDOR")',
        '(command "_.QSAVE")',
        '(command "_.QUIT" "_Y")',
    ]
    script.write_text("\n".join(clean), encoding="ascii")
    environment = dict(os.environ)
    environment["EPY_CORRIDOR_REQUEST"] = str(request)
    environment["EPY_EXTRACTCORRIDOR_REQUEST"] = str(extract)
    started = time.time()
    process = subprocess.Popen(
        [str(acad), str(target), "/b", str(script)],
        env=environment,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        deadline = started + 900
        while time.time() < deadline:
            time.sleep(10)
            if process.poll() is not None:
                break
            reports = [
                root / WORK / "corridor.report.json",
                root / WORK / "corridor_sections.report.json",
            ]
            if all(p.is_file() and p.stat().st_mtime > started
                   for p in reports):
                time.sleep(10)
                break
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=30)
            except subprocess.TimeoutExpired:
                process.kill()
        script.unlink(missing_ok=True)
    return target


def _subgrade(dxf_path: Path) -> int:
    """AÃ±adir la franja de subrasante bajo cada secciÃ³n (M4)."""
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


def _run_stages(
    config_path: Path, root: Path, version: str, *, render: bool,
) -> list[str]:
    """Cadena determinista de secciones, corredor, apariencia y subrasante."""
    from epy_dynamo._autonomy import terrain

    config = open_config(config_path)
    work = root / WORK
    work.mkdir(parents=True, exist_ok=True)
    reference = root / REFERENCE
    index = work / "sections_index.epyx"
    terrain.index_sections(reference, index)
    coverage = terrain.structure_coverage(index, reference)
    (work / "structure_coverage.epyx").write_text(
        json.dumps(coverage, ensure_ascii=False, indent=1), encoding="utf-8")
    axis_crown = work / "axis_crown.epyx"
    mesh = root / MODEL_DIR / "axis.mesh.json"
    native = work / "civil_native.epyx"
    terrain.translate_model(axis_crown, index, mesh, native)
    request = work / "corridor_request.json"
    terrain.write_corridor_request(native, request, index_path=index)
    extract = work / "corridor_extract_request.json"
    extract.write_text(json.dumps({
        "CorridorPrefix": "COR_",
        "OutDir": str(work),
        "Report": "corridor_sections.report.json",
    }, indent=1), encoding="utf-8")
    _run_civil_corridor(config, root, request, extract, version)
    diagnostic = terrain.top_line_diagnostic(
        work / "corridor_sections.report.json", index,
        axis_crown, work / "top_line_diag.epyx", tol=0.001)
    rows = diagnostic["sections"]
    mean = sum(row["within_1mm"] for row in rows) / max(len(rows), 1)
    worst = min(row["within_1mm"] for row in rows) if rows else 0.0
    (work / "corridor_acceptance.epyx").write_text(json.dumps({
        "tolerance_m": 0.001, "sections": rows, "count": len(rows),
        "mean": round(mean, 4), "min": round(worst, 4),
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    from epy_dynamo._autonomy import appearance_job

    result = appearance_job.apply_appearance(
        config_path, render=render, force=True)
    warnings: list[str] = []
    if not result.get("ok"):
        warnings.append(str(result.get("error")))
    dxf = root / MODEL_DIR / "SECCIONES_REALES_ENTREGA.dxf"
    if dxf.is_file():
        _subgrade(dxf)
    return warnings


def _package_delivery(
    config_path: Path, root: Path, version: str, package: ModelPackage,
) -> Path:
    from epy_dynamo._autonomy.versioning import ProjectVersions

    folder = root / DELIVERY / f"ENTREGA_{version}"
    work = root / WORK
    files = {
        "SECCIONES_REALES_ENTREGA.dxf":
            root / MODEL_DIR / "SECCIONES_REALES_ENTREGA.dxf",
        "PLANOS_SECCIONES.pdf": root / MODEL_DIR / "PLANOS_SECCIONES.pdf",
        "COMPARACION_APARIENCIA.pdf":
            root / MODEL_DIR / "comparacion" / "COMPARACION_APARIENCIA.pdf",
        "proyecto.kepy": root / "proyecto.kepy",
        "evidencia/sections_index.epyx": work / "sections_index.epyx",
        "evidencia/corridor_acceptance.epyx":
            work / "corridor_acceptance.epyx",
        "evidencia/structure_coverage.epyx":
            work / "structure_coverage.epyx",
        "evidencia/corridor_sections.report.json":
            work / "corridor_sections.report.json",
        "evidencia/tin_topo.report.json": work / "tin_topo.report.json",
        "evidencia/appearance.epyx": work / "appearance.epyx",
        "TOPOGRAFIA_PE1.dwg": root / CORRIDOR_DIR / "TOPOGRAFIA_PE1.dwg",
    }
    corridor = root / CORRIDOR_DIR / f"Civil_Corredor_{version}.dwg"
    if corridor.is_file():
        files[f"Civil_Corredor_{version}.dwg"] = corridor
    if folder.exists():
        shutil.rmtree(folder)
    for relative, source in files.items():
        if source.is_file():
            target = folder / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
    acceptance = work / "corridor_acceptance.epyx"
    metrics = ""
    if acceptance.is_file():
        data = json.loads(acceptance.read_text(encoding="utf-8-sig"))
        sections = data.get("sections") or []
        rod = sum(s.get("steps_rodamiento", 0) for s in sections)
        jard = sum(s.get("steps_jardinera", 0) for s in sections)
        metrics = (
            f"- Aceptacion 1 mm: {data.get('mean')} media / "
            f"{data.get('min')} min ({rod} rodamiento; {jard} jardinera).\n"
        )
    structure = ""
    coverage_path = work / "structure_coverage.epyx"
    if coverage_path.is_file():
        coverage = json.loads(coverage_path.read_text(encoding="utf-8-sig"))
        structure = (
            f"- Estructura (1 mm): {coverage.get('mean')} media / "
            f"{coverage.get('min')} min; exact={coverage.get('exact')}.\n"
        )
    topo = "- Topografia: TOPOGRAFIA_PE1.dwg + tin_topo.report.json.\n"
    leeme = (
        f"# ENTREGA {version}\n\n"
        f"Generada: {_now()}\n"
        f"Paquete: {package.path.name} ({package.sha256[:16]})\n\n"
        f"{metrics}{structure}{topo}"
        "- Snapshot kepy: `proyecto.kepy`.\n"
        "- Evidencia: `evidencia/`.\n"
    )
    (folder / "LEEME.md").write_text(leeme, encoding="utf-8")
    zip_path = root / DELIVERY / f"ENTREGA_{version}.zip"
    zip_path.unlink(missing_ok=True)
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for item in sorted(folder.rglob("*")):
            if item.is_file():
                archive.write(item, item.relative_to(folder))
    with contextlib.suppress(Exception):
        ProjectVersions(root).pack_zepy(
            root / DELIVERY / f"entrega_{version}.zepy",
            [str(package.path)],
        )
    return zip_path


def apply_model_change(
    config_path: str | Path,
    package: ModelPackage | str | Path,
    *,
    dry_run: bool = False,
    force: bool = False,
    render: bool = True,
) -> dict[str, Any]:
    """Reprocesar un paquete nuevo de principio a fin (o en seco)."""
    if not isinstance(package, ModelPackage):
        package = inspect_package(package)
    config = open_config(config_path)
    root = Path(config.project.root)
    plan = plan_model_change(config_path, package)
    if dry_run:
        return {"ok": True, "dry_run": True, "plan": plan.__dict__}
    if plan.noop and not force:
        return {"ok": True, "noop": True, "plan": plan.__dict__}
    lock = _lock(root)
    report: dict[str, Any] = {
        "version": package.version, "package": str(package.path),
        "package_sha256": package.sha256, "started_at": _now(),
        "plan": plan.__dict__, "stages": {}, "warnings": [],
    }
    try:
        backup = _backup(root, package.version)
        report["backup"] = str(backup)
        started = time.time()
        staged = _input_stage(Path(config_path), root, package)
        report["stages"]["input"] = {
            "seconds": round(time.time() - started, 2),
            "staged": str(staged["staged"]),
        }
        started = time.time()
        if "index" in plan.stages or force:
            report["warnings"] += _run_stages(
                Path(config_path), root, package.version, render=render)
            report["stages"]["sections"] = {
                "seconds": round(time.time() - started, 2)}
        else:
            report["stages"]["sections"] = {"skipped": True}
        started = time.time()
        delivery = _package_delivery(
            Path(config_path), root, package.version, package)
        report["stages"]["delivery"] = {
            "seconds": round(time.time() - started, 2),
            "zip": str(delivery),
        }
        state = {
            "package_sha256": package.sha256,
            "version": package.version,
            "processed_at": _now(),
            "delivery": str(delivery),
        }
        state_path = root / AUTONOMY / STATE_NAME
        state_path.parent.mkdir(parents=True, exist_ok=True)
        state_path.write_text(
            json.dumps(state, indent=1, ensure_ascii=False),
            encoding="utf-8")
        report["ok"] = True
    except Exception as exc:  # noqa: BLE001 - el reporte explica el fallo
        report["ok"] = False
        report["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        lock.unlink(missing_ok=True)
        report["finished_at"] = _now()
        report_path = root / AUTONOMY / f"reprocess_{package.version}.json"
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(
            json.dumps(report, indent=1, ensure_ascii=False, default=str),
            encoding="utf-8")
    return report


def reprocess_model(
    config_path: str | Path, package: str | Path, **kwargs: Any,
) -> dict[str, Any]:
    """Alias cÃ³modo para ``apply_model_change``."""
    return apply_model_change(config_path, package, **kwargs)


def main(argv: list[str] | None = None) -> int:
    """CLI: ``python -m epy_dynamo._autonomy.reprocess``."""
    import argparse

    parser = argparse.ArgumentParser(
        description="Reprocesar un paquete nuevo de modelo.")
    parser.add_argument("--config", required=True)
    parser.add_argument("--input", required=True)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--no-render", action="store_true")
    args = parser.parse_args(argv)
    result = apply_model_change(
        args.config, args.input, dry_run=args.dry_run,
        force=args.force, render=not args.no_render)
    print(json.dumps(result, indent=1, ensure_ascii=False, default=str))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())


