"""The workspace runner and its verification."""

from __future__ import annotations

import json

import pytest

from epy_dynamo._core._pipeline import (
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
