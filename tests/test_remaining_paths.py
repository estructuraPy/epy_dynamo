"""Paths the other tests leave out: refusals, fallbacks, process plumbing."""

from __future__ import annotations

import io
import json
import runpy
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from epy_dynamo._config import _loader
from epy_dynamo._core import _config as cfg
from epy_dynamo._core._config import (
    ConfigError,
    PipelineConfig,
    default_pipeline,
    open_config,
)
from epy_dynamo._core._pipeline import PipelineError, PipelineRunner
from epy_dynamo.epy_suite_connect import _studio
from epy_dynamo.epy_suite_connect._studio import _registration
from epy_dynamo.epy_suite_connect._studio._connect import open_app
from epy_dynamo.epy_suite_connect._studio._manifest import manifest

HEADER = {
    "config_id": "demo",
    "version": "1.0.0",
    "description": "d",
    "audit_status": "n_a",
    "audit_notes": "n",
    "references": {"entries": []},
}


class TestTheBundledCatalogLoader:
    def _catalog(self, tmp_path, monkeypatch, document):
        (tmp_path / "demo.epyson").write_text(
            json.dumps(document), encoding="utf-8"
        )
        monkeypatch.setattr(_loader, "config_dir", lambda: tmp_path)

    def test_a_catalog_that_is_not_an_object_is_refused(
        self, tmp_path, monkeypatch
    ):
        self._catalog(tmp_path, monkeypatch, [1])
        with pytest.raises(ValueError, match="must contain a JSON object"):
            _loader.read_epyson("demo")

    def test_a_catalog_missing_a_header_key_is_refused_by_name(
        self, tmp_path, monkeypatch
    ):
        self._catalog(tmp_path, monkeypatch, {"config_id": "demo"})
        with pytest.raises(ValueError, match="is missing"):
            _loader.read_epyson("demo")

    def test_a_catalog_declaring_another_id_is_refused(
        self, tmp_path, monkeypatch
    ):
        self._catalog(tmp_path, monkeypatch, {**HEADER, "config_id": "other"})
        with pytest.raises(ValueError, match="declares config_id='other'"):
            _loader.read_epyson("demo")

    def test_a_text_asset_is_read_from_the_package_folder(
        self, tmp_path, monkeypatch
    ):
        (tmp_path / "note.txt").write_text("hello", encoding="utf-8")
        monkeypatch.setattr(_loader, "config_dir", lambda: tmp_path)
        assert _loader.asset_text("note.txt") == "hello"

    def test_a_text_asset_falls_back_to_the_package_resources(
        self, tmp_path, monkeypatch
    ):
        monkeypatch.setattr(_loader, "config_dir", lambda: tmp_path)
        assert "pipeline" in _loader.asset_text("pipeline.epyson")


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
        assert cfg.settings_document()["config_id"] == "settings"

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


class _Pipe:
    def __init__(self, lines, code=0):
        self.stdout = io.StringIO("".join(lines))
        self._code = code

    def wait(self):
        return self._code


class TestTheRunner:
    def test_a_run_forwards_every_line_and_returns_the_exit_code(
        self, workspace, monkeypatch
    ):
        import subprocess

        runner = PipelineRunner(workspace)
        monkeypatch.setattr(
            PipelineRunner, "command", lambda self, stage="all": ["x", stage]
        )
        monkeypatch.setattr(
            subprocess, "Popen", lambda *a, **k: _Pipe(["one\r\n", "two\n"], 3)
        )
        seen: list[str] = []
        assert runner.run("tin", seen.append) == 3
        assert seen == ["one", "two"]
        monkeypatch.setattr(
            subprocess, "Popen", lambda *a, **k: _Pipe(["x\n"])
        )
        assert runner.run() == 0

    def test_a_process_that_cannot_start_is_refused_by_name(
        self, workspace, monkeypatch
    ):
        import subprocess

        def boom(*_a, **_k):
            raise OSError("no exe")

        monkeypatch.setattr(
            PipelineRunner, "command", lambda self, stage="all": ["x"]
        )
        monkeypatch.setattr(subprocess, "Popen", boom)
        with pytest.raises(PipelineError, match="no se pudo ejecutar"):
            PipelineRunner(workspace).run()

    def test_no_powershell_is_refused(self, workspace, monkeypatch):
        monkeypatch.setattr(PipelineRunner, "_powershell", lambda self: None)
        with pytest.raises(PipelineError, match="PowerShell"):
            PipelineRunner(workspace).command()

    def test_powershell_is_found_by_either_name(self, workspace, monkeypatch):
        import shutil

        monkeypatch.setattr(
            shutil,
            "which",
            lambda name: "C:/ps/pwsh" if name == "powershell" else None,
        )
        assert PipelineRunner(workspace)._powershell() == "C:/ps/pwsh"

    def test_an_unreadable_last_run_report_fails_the_check(self, workspace):
        runner = PipelineRunner(workspace)
        runner.logs_dir.mkdir(parents=True, exist_ok=True)
        (runner.logs_dir / "last_run.json").write_text("{", encoding="utf-8")
        result = runner.verify()
        assert (
            not result.ok
            and result.details[0].key == "report"
            and not result.details[0].ok
        )

    def test_a_stage_without_a_record_fails_and_a_long_failure_list_is_cut(
        self, workspace
    ):
        runner = PipelineRunner(workspace)
        runner.logs_dir.mkdir(parents=True, exist_ok=True)
        (runner.logs_dir / "last_run.json").write_text(
            json.dumps(
                {
                    "stage": "all",
                    "stages": {
                        "revit": "bad",
                        "tin": {"ok": True, "detail": "d"},
                    },
                }
            ),
            encoding="utf-8",
        )
        result = runner.verify()
        assert not result.ok and result.summary.endswith("...")

    def test_a_report_that_is_a_list_is_treated_as_empty(self, workspace):
        runner = PipelineRunner(workspace)
        runner.logs_dir.mkdir(parents=True, exist_ok=True)
        (runner.logs_dir / "last_run.json").write_text("[]", encoding="utf-8")
        assert not runner.verify().ok

    def test_stage_filters_skip_the_stages_that_did_not_run(self, workspace):
        runner = PipelineRunner(workspace)
        runner.logs_dir.mkdir(parents=True, exist_ok=True)
        (runner.logs_dir / "last_run.json").write_text(
            json.dumps({"stage": "revit", "stages": {}}), encoding="utf-8"
        )
        keys = {c.key for c in runner.verify().details}
        assert "stage:revit" in keys and "stage:tin" not in keys

    def test_reports_are_read_or_refused_by_name(self, workspace):
        runner = PipelineRunner(workspace)
        with pytest.raises(PipelineError, match="no existe el reporte"):
            runner.read_report("r.json")
        runner.out_dir.mkdir(parents=True, exist_ok=True)
        (runner.out_dir / "r.json").write_text("{", encoding="utf-8")
        with pytest.raises(PipelineError, match="ilegible"):
            runner.read_report("r.json")
        (runner.out_dir / "r.json").write_text("[]", encoding="utf-8")
        with pytest.raises(PipelineError, match="objeto JSON"):
            runner.read_report("r.json")
        (runner.out_dir / "r.json").write_text('{"a": 1}', encoding="utf-8")
        assert runner.read_report("r.json") == {"a": 1}

    @pytest.mark.parametrize(
        ("platform", "expected"),
        [("win32", "startfile"), ("darwin", "open"), ("linux", "xdg-open")],
    )
    def test_the_output_folder_opens_in_the_platform_file_manager(
        self, workspace, monkeypatch, platform, expected
    ):
        import os
        import subprocess

        calls: list[object] = []
        monkeypatch.setattr(sys, "platform", platform)
        monkeypatch.setattr(
            os,
            "startfile",
            lambda p: calls.append(("startfile", p)),
            raising=False,
        )
        monkeypatch.setattr(
            subprocess, "Popen", lambda argv: calls.append((argv[0], argv[1]))
        )
        PipelineRunner(workspace).open_output()
        assert calls[0][0] == expected


class TestTheStudioContract:
    def test_a_registering_application_lists_its_document_types(
        self, monkeypatch
    ):
        entry = replace(
            manifest(), register="default", document_types=("epyson",)
        )
        monkeypatch.setattr(_registration, "manifest", lambda: entry)
        lines = _registration.register(["--as-default"])
        assert "as default" in lines[0] and lines[1].strip().startswith(
            ".epyson"
        )
        assert "as openwith" in _registration.register([])[0]
        assert "registration removed" in _registration.unregister()[0]

    def test_no_implicit_handoff_is_opened(self):
        assert open_app() is None
        assert _studio is not None


def test_the_module_entry_point_exits_with_the_application_status(monkeypatch):
    import epy_dynamo.app

    monkeypatch.setattr(epy_dynamo.app, "main", lambda *a, **k: 7)
    with pytest.raises(SystemExit) as raised:
        runpy.run_module("epy_dynamo", run_name="__main__")
    assert raised.value.code == 7


def test_no_powershell_on_the_path_finds_nothing(workspace, monkeypatch):
    import shutil

    monkeypatch.setattr(shutil, "which", lambda name: None)
    assert PipelineRunner(workspace)._powershell() is None
