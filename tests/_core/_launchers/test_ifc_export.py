"""The IFC export launcher: job, journal, wait loop and refusals."""

from __future__ import annotations

import ast
import json
import subprocess
from pathlib import Path

import pytest

from epy_dynamo._core._launchers import _ifc_export
from epy_dynamo._core._launchers._ifc_export import (
    GRAPH_FILE,
    JOB_ENV,
    IfcExportError,
    IfcExportJob,
    export_ifc,
    journal_text,
    revit_executable,
    write_job,
)


class _Process:
    """A stand-in for the Revit process."""

    def __init__(self, polls, write=None):
        self._polls = list(polls)
        self._write = write
        self.terminated = False
        self.killed = False
        self.stuck = False

    def poll(self):
        if self._write is not None:
            self._write()
            self._write = None
        return self._polls.pop(0) if len(self._polls) > 1 else self._polls[0]

    def terminate(self):
        self.terminated = True

    def wait(self, timeout):
        if self.stuck:
            raise subprocess.TimeoutExpired("revit", timeout)

    def kill(self):
        self.killed = True


@pytest.fixture
def job(tmp_path):
    (tmp_path / "model.rvt").write_bytes(b"x")
    return IfcExportJob(
        model=tmp_path / "model.rvt",
        folder=tmp_path / "out",
        name="model.ifc",
        ifc_version="IFC4RV",
        base_quantities=True,
        options={"SitePlacement": "0"},
    )


@pytest.fixture
def revit(tmp_path):
    exe = tmp_path / "Revit.exe"
    exe.write_bytes(b"x")
    return exe


class _Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def test_the_bundled_graph_embeds_a_script_that_matches_its_source():
    graph = json.loads(GRAPH_FILE.read_text(encoding="utf-8"))
    code = graph["Nodes"][0]["Code"]
    ast.parse(code)
    assert code == GRAPH_FILE.with_suffix(".py").read_text(encoding="utf-8")
    assert JOB_ENV in code


def test_the_job_document_carries_every_field_the_graph_reads(job, tmp_path):
    path = write_job(job, tmp_path / "job.json", tmp_path / "result.json")
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data == {
        "model": str(job.model),
        "folder": str(job.folder),
        "name": "model.ifc",
        "ifc_version": "IFC4RV",
        "base_quantities": True,
        "options": {"SitePlacement": "0"},
        "result": str(tmp_path / "result.json"),
    }


def test_the_journal_starts_dynamo_on_the_graph_in_automation_mode(tmp_path):
    text = journal_text(tmp_path / "g.dyn", tmp_path / "m.rvt")
    assert text.startswith("'C ") and "Set Jrn = CrsJournalScript" in text
    assert '"dynPath", "' in text
    assert '"dynAutomation", "true"' in text
    assert "ID_VISUAL_PROGRAMMING_DYNAMO" in text
    assert "ID_REVIT_FILE_OPEN" in text and "m.rvt" in text
    assert 'APIStringStringMapJournalData", 5,' in text


@pytest.mark.parametrize("missing", ["revit", "model", "graph"])
def test_a_missing_input_is_refused_by_name(missing, job, revit, tmp_path):
    exe = tmp_path / "none.exe" if missing == "revit" else revit
    model_job = (
        IfcExportJob(
            tmp_path / "none.rvt", job.folder, job.name, "IFC4RV", True, {}
        )
        if missing == "model"
        else job
    )
    graph = tmp_path / "none.dyn" if missing == "graph" else GRAPH_FILE
    with pytest.raises(
        IfcExportError,
        match=missing.capitalize() if missing == "revit" else missing,
    ):
        export_ifc(
            model_job,
            revit_exe=exe,
            workdir=tmp_path / "w",
            timeout_s=1,
            graph=graph,
        )


def test_the_result_the_graph_writes_is_returned_and_the_process_is_stopped(
    job, revit, tmp_path
):
    clock = _Clock()
    work = tmp_path / "w"
    seen = {}

    def start(argv, env):
        seen["argv"], seen["env"] = argv, env
        (job.folder / job.name).write_text("ISO-10303-21;", encoding="utf-8")
        return _Process(
            [None],
            write=lambda: (work / "ifc_export.result.json").write_text(
                json.dumps(
                    {
                        "ok": True,
                        "detail": "exported",
                        "file": str(job.folder / job.name),
                    }
                ),
                encoding="utf-8",
            ),
        )

    result = export_ifc(
        job,
        revit_exe=revit,
        workdir=work,
        timeout_s=60,
        start=start,
        clock=clock,
        sleep=clock.sleep,
    )
    assert (
        result.ok
        and result.detail == "exported"
        and result.file == job.folder / job.name
    )
    assert seen["argv"][0] == str(revit) and seen["argv"][1].endswith(
        "ifc_export.journal.txt"
    )
    assert Path(seen["env"][JOB_ENV]).name == "ifc_export.job.json"


def test_a_failed_export_without_a_file_is_reported_not_raised(
    job, revit, tmp_path
):
    clock = _Clock()
    work = tmp_path / "w"
    process = _Process(
        [None],
        write=lambda: (work / "ifc_export.result.json").write_text(
            json.dumps({"ok": False, "detail": "boom"}), encoding="utf-8"
        ),
    )
    result = export_ifc(
        job,
        revit_exe=revit,
        workdir=work,
        timeout_s=60,
        start=lambda argv, env: process,
        clock=clock,
        sleep=clock.sleep,
    )
    assert not result.ok and result.file is None and result.detail == "boom"
    assert process.terminated


def test_revit_ending_before_a_result_is_refused(job, revit, tmp_path):
    clock = _Clock()
    with pytest.raises(IfcExportError, match="ended before"):
        export_ifc(
            job,
            revit_exe=revit,
            workdir=tmp_path / "w",
            timeout_s=60,
            start=lambda argv, env: _Process([1]),
            clock=clock,
            sleep=clock.sleep,
        )


def test_the_ceiling_stops_the_process_it_started(job, revit, tmp_path):
    clock = _Clock()
    process = _Process([None])
    process.stuck = True
    with pytest.raises(IfcExportError, match="no result within 10 s"):
        export_ifc(
            job,
            revit_exe=revit,
            workdir=tmp_path / "w",
            timeout_s=10,
            poll_s=4,
            start=lambda argv, env: process,
            clock=clock,
            sleep=clock.sleep,
        )
    assert process.terminated and process.killed


def test_the_module_publishes_its_names():
    assert set(_ifc_export.__all__) >= {"export_ifc", "IfcExportJob"}


def test_the_revit_exe_resolves_from_the_declared_value_then_the_environment(
    monkeypatch, tmp_path
):
    exe = tmp_path / "Revit.exe"
    assert revit_executable({"exe": str(exe)}) == exe
    monkeypatch.setenv("EPY_TEST_REVIT_EXE", str(exe))
    assert (
        revit_executable({"exe": "", "exe_env": "EPY_TEST_REVIT_EXE"}) == exe
    )


def test_a_revit_exe_that_cannot_be_found_is_refused_naming_the_keys(
    monkeypatch,
):
    monkeypatch.delenv("EPY_TEST_REVIT_EXE", raising=False)
    with pytest.raises(
        IfcExportError,
        match="revit.exe_env.*EPY_TEST_REVIT_EXE.*revit.exe_glob",
    ):
        revit_executable(
            {"exe": "", "exe_env": "EPY_TEST_REVIT_EXE", "exe_glob": ""}
        )


@pytest.mark.parametrize("claims_success", [True, False])
def test_no_partial_file_survives_and_a_missing_file_is_a_named_failure(
    claims_success, job, revit, tmp_path
):
    clock = _Clock()
    work = tmp_path / "w"
    target = job.folder / job.name
    report = {"ok": claims_success, "detail": "d", "file": str(target)}
    if not claims_success:
        job.folder.mkdir(parents=True, exist_ok=True)
        target.write_text("partial", encoding="utf-8")
    process = _Process(
        [None],
        write=lambda: (work / "ifc_export.result.json").write_text(
            json.dumps(report), encoding="utf-8"
        ),
    )
    result = export_ifc(
        job,
        revit_exe=revit,
        workdir=work,
        timeout_s=60,
        start=lambda argv, env: process,
        clock=clock,
        sleep=clock.sleep,
    )
    assert not result.ok and result.file is None and not target.exists()
    if claims_success:
        assert "no IFC file exists" in result.detail
