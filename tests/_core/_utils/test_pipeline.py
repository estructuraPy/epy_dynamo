"""The workspace runner and its verification."""

from __future__ import annotations

import io
import json
import sys

import pytest

from epy_dynamo._core._utils._pipeline import (
    CIVIL_DWG,
    LAST_RUN,
    SECTIONS_REPORT,
    TIN_REPORT,
    PipelineError,
    PipelineRunner,
    safe_name,
)


def test_every_prerequisite_is_satisfied(workspace):
    runner = PipelineRunner(workspace)
    assert runner.checks()
    assert runner.missing() == []


def test_missing_runner_is_reported(workspace):
    target = (
        workspace.workspace_root
        / "stages/01_revit/runners/revit/bin/RevitExportRunner.dll"
    )
    target.unlink()
    runner = PipelineRunner(workspace)
    assert [check.key for check in runner.missing()] == ["revit_runner"]


def test_command_points_at_the_script_and_document(workspace):
    runner = PipelineRunner(workspace)
    command = runner.command("revit")
    assert (
        command[0]
        .lower()
        .endswith(("powershell.exe", "powershell", "pwsh.exe", "pwsh"))
    )
    assert "-File" in command
    assert str(runner.script) in command
    assert str(workspace.config_path) in command
    assert command[-1] == "revit"


def test_command_requires_the_script(workspace):
    runner = PipelineRunner(workspace)
    runner.script.unlink()
    with pytest.raises(PipelineError):
        runner.command("all")


def test_verify_without_a_run(workspace):
    result = PipelineRunner(workspace).verify()
    assert not result.ok
    assert any(check.key == "report" for check in result.details)


def test_verify_accepts_complete_outputs(workspace):
    runner = PipelineRunner(workspace)
    out = runner.out_dir
    out.mkdir(parents=True, exist_ok=True)
    for name in ("3D_Carretera.dwg", "3D_Topo.dwg", CIVIL_DWG):
        (out / name).write_bytes(b"dwg")
    (out / TIN_REPORT).write_text("{}", encoding="utf-8")
    (out / SECTIONS_REPORT).write_text("{}", encoding="utf-8")
    logs = runner.logs_dir
    logs.mkdir(parents=True, exist_ok=True)
    (logs / LAST_RUN).write_text(
        json.dumps(
            {
                "stages": {
                    "revit": {"ok": True},
                    "tin": {"ok": True},
                    "sections": {"ok": True},
                }
            }
        ),
        encoding="utf-8",
    )
    result = runner.verify()
    assert result.ok
    assert "verificadas" in result.summary
    assert result.report


def test_verify_reports_a_missing_view(workspace):
    runner = PipelineRunner(workspace)
    out = runner.out_dir
    out.mkdir(parents=True, exist_ok=True)
    for name in ("3D_Carretera.dwg", CIVIL_DWG):
        (out / name).write_bytes(b"dwg")
    (out / TIN_REPORT).write_text("{}", encoding="utf-8")
    (out / SECTIONS_REPORT).write_text("{}", encoding="utf-8")
    (runner.logs_dir / LAST_RUN).write_text(
        json.dumps(
            {
                "stages": {
                    "revit": {"ok": True},
                    "tin": {"ok": True},
                    "sections": {"ok": True},
                }
            }
        ),
        encoding="utf-8",
    )
    result = runner.verify()
    assert not result.ok
    assert any(
        check.label == "DWG 3D_Topo" and not check.ok
        for check in result.details
    )


def test_read_report(workspace):
    runner = PipelineRunner(workspace)
    runner.out_dir.mkdir(parents=True, exist_ok=True)
    (runner.out_dir / TIN_REPORT).write_text(
        json.dumps({"surface": "Carretera"}), encoding="utf-8"
    )
    assert runner.read_report(TIN_REPORT)["surface"] == "Carretera"
    with pytest.raises(PipelineError):
        runner.read_report("nope.json")


def test_safe_name_keeps_readable_names():
    assert safe_name("3D_Carretera") == "3D_Carretera"
    assert safe_name("vista/uno") == "vista_uno"
    assert safe_name("  ") == "vista"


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

    def test_powershell_is_found_by_either_name(
        self, workspace, monkeypatch, tmp_path
    ):
        import shutil

        pwsh = str(tmp_path / "ps" / "pwsh")
        monkeypatch.setattr(
            shutil,
            "which",
            lambda name: pwsh if name == "powershell" else None,
        )
        assert PipelineRunner(workspace)._powershell() == pwsh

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

        calls: list[tuple] = []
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


def test_no_powershell_on_the_path_finds_nothing(workspace, monkeypatch):
    import shutil

    monkeypatch.setattr(shutil, "which", lambda name: None)
    assert PipelineRunner(workspace)._powershell() is None


def test_verify_with_the_revit_stage_off_checks_no_view_drawing(workspace):
    workspace.stages.revit = False
    result = PipelineRunner(workspace).verify()
    assert not any(check.key.startswith("dwg:") for check in result.details)
