"""Reproceso de modelo: plan, lock, staging, entrega y cachÃ©."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

from epy_dynamo._autonomy import reprocess


def make_project(tmp_path: Path) -> tuple[Path, Path]:
    root = tmp_path / "PE-1"
    (root / "60_Dibujo" / "referencia").mkdir(parents=True)
    (root / "30_ModeloFisico" / ".work").mkdir(parents=True)
    (root / "30_ModeloFisico" / "corredor").mkdir(parents=True)
    (root / "90_Comunicaciones").mkdir(parents=True)
    (root / "60_Dibujo" / "referencia" / "C-301.dwg").write_bytes(b"old")
    document = {
        "config_id": "pipeline",
        "version": "1.0.0",
        "description": "reproceso de prueba del pipeline",
        "audit_status": "n_a",
        "project": {
            "root": str(root),
            "model": "30_ModeloFisico/model.rvt",
            "reference_zip": "60_Dibujo/referencia/_inputs/11_7_0/old.zip",
            "reference_pdf": "60_Dibujo/referencia/_inputs/11_7_0/old.pdf",
        },
        "civil3d": {"exe": str(tmp_path / "acad.exe")},
    }
    config = root / "pipeline.epyson"
    config.write_text(json.dumps(document), encoding="utf-8")
    return root, config


def make_package(tmp_path: Path) -> Path:
    package = tmp_path / "paseo_de_los_estudiantes_11_8_0.zip"
    with zipfile.ZipFile(package, "w") as archive:
        archive.writestr("paseo_11_8_0/dwg/C-301.dwg", b"new")
        archive.writestr("paseo_11_8_0/rvt/model.rvt", b"rvt")
        archive.writestr("paseo_11_8_0/pdf/paseo_11_8_0.pdf", b"pdf")
    return package


def test_inspect_package_reads_version_and_members(tmp_path: Path) -> None:
    package = reprocess.inspect_package(make_package(tmp_path))
    assert package.version == "11_8_0"
    assert "C-301.dwg" in package.dwgs
    assert package.rvt == "model.rvt"
    assert package.pdf == "paseo_11_8_0.pdf"


def test_plan_detects_changed_sheets_and_model(tmp_path: Path) -> None:
    root, config = make_project(tmp_path)
    plan = reprocess.plan_model_change(config, make_package(tmp_path))
    assert plan.changed_sheets == ["C-301.dwg"]
    assert plan.model_changed is True
    assert "index" in plan.stages
    assert plan.noop is False


def test_plan_is_noop_after_processing(tmp_path: Path) -> None:
    root, config = make_project(tmp_path)
    package = make_package(tmp_path)
    state = root / "_autonomy" / reprocess.STATE_NAME
    state.parent.mkdir(parents=True)
    sha = reprocess._sha_file(package)
    state.write_text(json.dumps({"package_sha256": sha}), encoding="utf-8")
    plan = reprocess.plan_model_change(config, package)
    assert plan.noop is True


def test_apply_stages_and_builds_delivery(tmp_path, monkeypatch) -> None:
    root, config = make_project(tmp_path)
    package_path = make_package(tmp_path)

    def fake_convert(config, dwg, dxf):
        dxf.write_text("dxf", encoding="utf-8")

    def fake_stages(config_path, project_root, version, *, render):
        model = project_root / "30_ModeloFisico"
        work = model / ".work"
        (model / "comparacion").mkdir(parents=True, exist_ok=True)
        (model / "SECCIONES_REALES_ENTREGA.dxf").write_bytes(b"dxf")
        (model / "PLANOS_SECCIONES.pdf").write_bytes(b"pdf")
        (model / "comparacion" / "COMPARACION_APARIENCIA.pdf").write_bytes(
            b"pdf")
        (work / "sections_index.epyx").write_text("{}", encoding="utf-8")
        (work / "corridor_acceptance.epyx").write_text(
            '{"mean": 0.99, "min": 0.97}', encoding="utf-8")
        (work / "structure_coverage.epyx").write_text(
            '{"exact": true}', encoding="utf-8")
        (work / "appearance.epyx").write_text("{}", encoding="utf-8")
        return []

    monkeypatch.setattr(reprocess, "_convert_dxf", fake_convert)
    monkeypatch.setattr(reprocess, "_run_stages", fake_stages)
    result = reprocess.apply_model_change(config, package_path)
    assert result["ok"] is True
    document = json.loads(config.read_text(encoding="utf-8"))
    assert document["project"]["model"] == "30_ModeloFisico/model.rvt"
    assert "_inputs/11_8_0" in document["project"]["reference_zip"]
    flat = root / "60_Dibujo" / "referencia" / "C-301.dwg"
    assert flat.read_bytes() == b"new"
    zip_path = root / "90_Comunicaciones" / "ENTREGA_11_8_0.zip"
    assert zip_path.is_file()
    with zipfile.ZipFile(zip_path) as archive:
        assert "zepy.json" not in archive.namelist()
        assert "SECCIONES_REALES_ENTREGA.dxf" in archive.namelist()
    state = json.loads(
        (root / "_autonomy" / reprocess.STATE_NAME).read_text(
            encoding="utf-8"))
    assert state["package_sha256"] == reprocess._sha_file(package_path)
    assert not (root / "_autonomy" / reprocess.LOCK_NAME).exists()


def test_lock_blocks_a_second_run(tmp_path) -> None:
    root, config = make_project(tmp_path)
    lock = root / "_autonomy" / reprocess.LOCK_NAME
    lock.parent.mkdir(parents=True)
    lock.write_text("{}", encoding="utf-8")
    with pytest.raises(reprocess.ReprocessError):
        reprocess.apply_model_change(config, make_package(tmp_path))

