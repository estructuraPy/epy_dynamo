"""The pipeline document: defaults, round trip and validation."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from epy_dynamo._core._schemas import _config as cfg
from epy_dynamo._core._schemas._config import (
    ConfigError,
    PipelineConfig,
    default_pipeline,
    open_config,
)


def test_default_pipeline_is_a_neutral_template():
    config = default_pipeline()
    assert config.project.name == "pipeline"
    assert config.workspace_root.name == "pipeline"
    assert config.revit.views


def test_round_trip(tmp_path):
    config = default_pipeline()
    config.project.root = str(tmp_path)
    config.project.source = str(tmp_path)
    config.project.model = "modelo.rvt"
    (tmp_path / "modelo.rvt").write_text("x", encoding="utf-8")
    config.path = tmp_path / "config" / "pipeline.epyson"
    saved = config.save()
    reopened = open_config(saved)
    assert reopened.project.model == "modelo.rvt"
    assert reopened.to_document()["config_id"] == "pipeline"
    assert reopened.civil3d.sample_interval == 10.0


def test_model_path_respects_relative_and_absolute(tmp_path):
    config = default_pipeline()
    config.project.source = str(tmp_path)
    config.project.model = "a.rvt"
    assert config.model_path == tmp_path / "a.rvt"
    absolute = tmp_path / "b.rvt"
    config.project.model = str(absolute)
    assert config.model_path == absolute


def test_validation_stops_on_missing_model(tmp_path):
    config = default_pipeline()
    config.project.source = str(tmp_path)
    config.project.model = "missing.rvt"
    config.revit.exe = str(tmp_path / "Revit.exe")
    config.civil3d.exe = str(tmp_path / "acad.exe")
    report = config.validate()
    assert not report.ok
    assert any("modelo" in error for error in report.errors)


def test_validation_warns_about_missing_hosts(tmp_path):
    config = default_pipeline()
    config.project.source = str(tmp_path)
    config.project.model = "modelo.rvt"
    (tmp_path / "modelo.rvt").write_text("x", encoding="utf-8")
    config.revit.exe = str(tmp_path / "Revit.exe")
    config.civil3d.exe = str(tmp_path / "acad.exe")
    report = config.validate()
    assert report.ok
    assert any("Revit" in warning for warning in report.warnings)


def test_validation_rejects_bad_sampling(tmp_path):
    config = default_pipeline()
    config.project.source = str(tmp_path)
    config.project.model = "modelo.rvt"
    (tmp_path / "modelo.rvt").write_text("x", encoding="utf-8")
    config.civil3d.sample_interval = 0
    config.civil3d.swath_left = 0
    report = config.validate()
    assert len([e for e in report.errors if "positiv" in e]) >= 2


def test_open_config_reports_bad_json(tmp_path):
    target = tmp_path / "pipeline.epyson"
    target.write_text("{", encoding="utf-8")
    with pytest.raises(ConfigError):
        open_config(target)


def test_open_config_requires_the_pipeline_id(tmp_path):
    target = tmp_path / "pipeline.epyson"
    target.write_text(json.dumps({"config_id": "otro"}), encoding="utf-8")
    with pytest.raises(ConfigError):
        open_config(target)


def test_open_config_rejects_arrays(tmp_path):
    target = tmp_path / "pipeline.epyson"
    target.write_text("[]", encoding="utf-8")
    with pytest.raises(ConfigError):
        open_config(target)


def test_from_document_rejects_unknown_id():
    with pytest.raises(ConfigError):
        PipelineConfig.from_document({"config_id": "x"})


def test_save_creates_the_folder(tmp_path):
    config = default_pipeline()
    config.project.root = str(tmp_path)
    target = tmp_path / "nested" / "pipeline.epyson"
    path = config.save(target)
    assert path == target
    assert path.is_file()
    assert config.path is not None
    assert Path(config.path) == target


class TestTheConfiguration:
    def test_a_document_of_another_kind_is_refused(self):
        with pytest.raises(ConfigError, match="config_id='pipeline'"):
            PipelineConfig.from_document({"config_id": "other"})

    def test_the_workspace_root_follows_the_document_then_the_working_folder(
        self, tmp_path, monkeypatch
    ):
        config = PipelineConfig()
        monkeypatch.chdir(tmp_path)
        assert config.workspace_root == Path.cwd()
        config.path = tmp_path / "config" / "pipeline.epyson"
        assert config.workspace_root == tmp_path.resolve()
        assert config.source_root == tmp_path.resolve()
        config.project.root = str(tmp_path / "root")
        assert config.workspace_root == tmp_path / "root"

    def test_the_config_path_defaults_inside_the_workspace(self, tmp_path):
        config = PipelineConfig()
        config.project.root = str(tmp_path)
        assert (
            config.config_path
            == tmp_path / config.paths.config / "pipeline.epyson"
        )
        assert config.folder("out") == tmp_path / config.paths.out

    def test_an_unreadable_file_is_refused_by_name(self, tmp_path):
        with pytest.raises(ConfigError, match="no se pudo leer"):
            open_config(tmp_path / "missing.epyson")

    def test_a_file_that_is_not_json_is_refused(self, tmp_path):
        bad = tmp_path / "bad.epyson"
        bad.write_text("{", encoding="utf-8")
        with pytest.raises(ConfigError, match="no es JSON"):
            open_config(bad)

    def test_a_file_that_is_not_an_object_is_refused(self, tmp_path):
        bad = tmp_path / "list.epyson"
        bad.write_text("[]", encoding="utf-8")
        with pytest.raises(ConfigError, match="debe contener un objeto"):
            open_config(bad)

    def test_the_application_settings_are_bundled(self):
        assert cfg.settings_document()["setting_id"] == "settings"

    def test_the_default_source_is_the_conventional_folder_when_it_exists(
        self, tmp_path, monkeypatch
    ):
        folder = tmp_path / "workspace" / "estructuraPy" / "dynamo"
        folder.mkdir(parents=True)
        (folder / "a.rvt").write_text("x", encoding="utf-8")
        monkeypatch.setenv("USERPROFILE", str(tmp_path))
        assert cfg._default_source() == folder
        assert default_pipeline().project.model == "a.rvt"

    def test_every_validation_problem_is_reported(self, tmp_path):
        config = default_pipeline()
        config.project.source = str(tmp_path)
        config.project.model = ""
        config.revit.export_setup = ""
        config.revit.views = []
        config.civil3d.surface_road = ""
        config.civil3d.surface_topo = ""
        config.civil3d.source_dwg = "missing.dwg"
        config.civil3d.sample_interval = 0.0
        config.civil3d.swath_left = 0.0
        report = config.validate()
        text = " | ".join(report.errors)
        for fragment in (
            "modelo de Revit",
            "exportación",
            "vistas",
            "carretera",
            "topografía",
            "DWG fuente",
            "intervalo",
            "bandas",
        ):
            assert fragment in text

    def test_equal_surface_names_all_stages_off_and_repeated_views_warn(
        self, tmp_path
    ):
        config = default_pipeline()
        config.project.source = str(tmp_path)
        config.project.model = "m.rvt"
        (tmp_path / "m.rvt").write_text("x", encoding="utf-8")
        config.civil3d.surface_topo = config.civil3d.surface_road
        config.civil3d.source_dwg = str(tmp_path / "src.dwg")
        (tmp_path / "src.dwg").write_text("x", encoding="utf-8")
        config.stages.revit = config.stages.tin = config.stages.sections = (
            False
        )
        config.revit.views = [config.revit.views[0], config.revit.views[0]]
        report = config.validate()
        assert any("comparten el mismo nombre" in e for e in report.errors)
        text = " | ".join(report.warnings)
        for fragment in ("etapas", "repetidos", "únicos"):
            assert fragment in text


def test_the_template_carries_no_machine_specific_host_path():
    from epy_dynamo._core._loaders import template

    document = template()
    for host in ("revit", "civil3d"):
        assert document[host]["exe"] == ""
        assert document[host]["exe_env"].startswith("EPY_")


def test_a_declared_exe_is_kept(monkeypatch):
    assert cfg._detected_exe({"exe": "x", "exe_env": "EPY_X"}) == "x"


def test_the_environment_names_the_host(monkeypatch, tmp_path):
    monkeypatch.setenv("EPY_CIVIL3D_EXE", str(tmp_path / "acad"))
    section = {"exe": "", "exe_env": "EPY_CIVIL3D_EXE"}
    assert cfg._detected_exe(section) == str(tmp_path / "acad")


def test_windows_finds_the_newest_install(monkeypatch, tmp_path):
    for year in ("2025", "2027"):
        exe = tmp_path / "Autodesk" / f"AutoCAD {year}" / "acad.exe"
        exe.parent.mkdir(parents=True)
        exe.write_text("x", encoding="utf-8")
    monkeypatch.delenv("EPY_CIVIL3D_EXE", raising=False)
    monkeypatch.delenv("PROGRAMFILES", raising=False)
    monkeypatch.setenv("PROGRAMFILES(X86)", str(tmp_path))
    monkeypatch.setattr(sys, "platform", "win32")
    section = {
        "exe": "",
        "exe_env": "EPY_CIVIL3D_EXE",
        "exe_glob": "Autodesk/AutoCAD */acad.exe",
    }
    newest = tmp_path / "Autodesk" / "AutoCAD 2027" / "acad.exe"
    assert cfg._detected_exe(section) == str(newest)
    monkeypatch.delenv("PROGRAMFILES(X86)")
    assert cfg._detected_exe(section) == ""


def test_off_windows_nothing_is_guessed(monkeypatch, tmp_path):
    monkeypatch.delenv("EPY_CIVIL3D_EXE", raising=False)
    monkeypatch.setenv("PROGRAMFILES", str(tmp_path))
    monkeypatch.setattr(sys, "platform", "linux")
    section = {
        "exe": "",
        "exe_env": "EPY_CIVIL3D_EXE",
        "exe_glob": "Autodesk/AutoCAD */acad.exe",
    }
    assert cfg._detected_exe(section) == ""
    assert cfg._detected_exe({"exe": ""}) == ""


def test_a_program_files_root_without_a_match_is_skipped(
    monkeypatch, tmp_path
):
    empty = tmp_path / "empty"
    empty.mkdir()
    exe = tmp_path / "x86" / "Autodesk" / "AutoCAD 2027" / "acad.exe"
    exe.parent.mkdir(parents=True)
    exe.write_text("x", encoding="utf-8")
    monkeypatch.delenv("EPY_CIVIL3D_EXE", raising=False)
    monkeypatch.setenv("PROGRAMFILES", str(empty))
    monkeypatch.setenv("PROGRAMFILES(X86)", str(tmp_path / "x86"))
    monkeypatch.setattr(sys, "platform", "win32")
    section = {
        "exe": "",
        "exe_env": "EPY_CIVIL3D_EXE",
        "exe_glob": "Autodesk/AutoCAD */acad.exe",
    }
    assert cfg._detected_exe(section) == str(exe)
