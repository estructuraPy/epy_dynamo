"""The IFC export launcher: journal, wait loop, refusals and file facts."""

from __future__ import annotations

import subprocess
from dataclasses import replace

import pytest

from epy_dynamo._core._utils import _ifc_export
from epy_dynamo._core._utils._ifc_export import (
    IfcExportError,
    IfcExportJob,
    describe_ifc,
    export_ifc,
    recorded_warnings,
    replay_journal_text,
    revit_executable,
)

IFC_TEXT = (
    "ISO-10303-21;\nHEADER;\n"
    "FILE_DESCRIPTION(('ViewDefinition [ReferenceView_V1.2]',"
    "'ExchangeRequirement [Structural]'),'2;1');\n"
    "FILE_SCHEMA(('IFC4'));\nENDSEC;\nDATA;\n"
    "#1=IFCELEMENTQUANTITY('g',#2,'Qto_WallBaseQuantities',$,$,(#3));\n"
    "#4=IFCELEMENTQUANTITY('h',#2,'Qto_WallBaseQuantities',$,$,(#3));\n"
    "#5=IFCELEMENTQUANTITY('i',#2,'Qto_SlabBaseQuantities',$,$,(#3));\n"
    "ENDSEC;\nEND-ISO-10303-21;\n"
)


class _Process:
    """A stand-in for the Revit process."""

    def __init__(self, polls, on_poll=None):
        self._polls = list(polls)
        self._on_poll = on_poll
        self.terminated = False
        self.killed = False
        self.stuck = False

    def poll(self):
        if self._on_poll is not None:
            self._on_poll()
        return self._polls.pop(0) if len(self._polls) > 1 else self._polls[0]

    def terminate(self):
        self.terminated = True

    def wait(self, timeout):
        if self.stuck:
            raise subprocess.TimeoutExpired("revit", timeout)

    def kill(self):
        self.killed = True


class _Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


@pytest.fixture
def job(tmp_path):
    (tmp_path / "model.rvt").write_bytes(b"x")
    return IfcExportJob(
        model=tmp_path / "model.rvt",
        folder=tmp_path / "out",
        name="renamed.ifc",
        setup_index=8,
        setup_name="IFC4 Reference View [Structural]",
    )


@pytest.fixture
def revit(tmp_path):
    exe = tmp_path / "Revit.exe"
    exe.write_bytes(b"x")
    return exe


def _run(job, revit, tmp_path, process, timeout_s=60):
    clock = _Clock()
    return export_ifc(
        job,
        revit_exe=revit,
        workdir=tmp_path / "w",
        timeout_s=timeout_s,
        start=lambda argv, env: process,
        clock=clock,
        sleep=clock.sleep,
    )


def test_the_journal_replays_the_export_with_the_named_setup(job):
    text = replay_journal_text(job)
    assert text.startswith("'C ") and "Set Jrn = CrsJournalScript" in text
    assert "ID_REVIT_FILE_OPEN" in text and str(job.model) in text
    assert "ID_EXPORT_IFC" in text
    assert ".Select(8,IFC4 Reference View [Structural])" in text
    assert "buttonNext).Click()" in text


def test_the_open_warning_answer_is_written_only_when_declared(job):
    assert "Error dialog" not in replay_journal_text(job)
    warned = replace(job, open_warnings=3)
    text = replay_journal_text(warned)
    assert '"0 failures, 0 errors, 3 warnings"' in text
    assert "Dialog_Revit_DocWarnDialog" in text


def test_a_task_dialog_is_answered_and_reported(job, revit, tmp_path):
    asked = replace(
        job, task_answers=(('Missing "link"?\nWhat now?', "1001"),)
    )
    text = replay_journal_text(asked)
    assert (
        'Jrn.Data "TaskDialogResult", "Missing ""link""?" & vbLf & "What '
        'now?", "<unknown>", "1001"' in text
    )
    written = job.model.with_suffix(".ifc")
    process = _Process(
        [None],
        on_poll=lambda: written.write_text(IFC_TEXT, encoding="utf-8"),
    )
    result = _run(asked, revit, tmp_path, process)
    assert "answered 'Missing \"link\"?'" in result.detail


@pytest.mark.parametrize("missing", ["revit", "model"])
def test_a_missing_input_is_refused_by_name(missing, job, revit, tmp_path):
    exe = tmp_path / "none.exe" if missing == "revit" else revit
    if missing == "model":
        job.model.unlink()
    with pytest.raises(IfcExportError, match="not found"):
        _run(job, exe, tmp_path, _Process([None]))


def test_a_stable_file_is_moved_to_the_job_folder(job, revit, tmp_path):
    written = job.model.with_suffix(".ifc")
    process = _Process(
        [None],
        on_poll=lambda: written.write_text(IFC_TEXT, encoding="utf-8"),
    )
    result = _run(job, revit, tmp_path, process)
    assert result.ok and result.file == job.folder / "renamed.ifc"
    assert result.file is not None
    assert result.file.read_text(encoding="utf-8") == IFC_TEXT
    assert not written.exists() and process.terminated
    assert "Structural" in result.detail


def test_revit_ending_early_leaves_no_partial_file(job, revit, tmp_path):
    written = job.model.with_suffix(".ifc")
    wrote = []

    def partial():
        if not wrote:
            wrote.append(written.write_text("par", "utf-8"))

    process = _Process([0], on_poll=partial)
    with pytest.raises(IfcExportError, match="ended"):
        _run(job, revit, tmp_path, process)
    assert not written.exists()
    assert not (job.folder / job.name).exists()


def test_the_ceiling_stops_a_stuck_revit_by_its_handle(job, revit, tmp_path):
    process = _Process([None])
    process.stuck = True
    with pytest.raises(IfcExportError, match="no IFC within"):
        _run(job, revit, tmp_path, process, timeout_s=10)
    assert process.terminated and process.killed


def test_a_stale_file_from_an_earlier_run_is_not_reported(
    job, revit, tmp_path
):
    job.folder.mkdir()
    (job.folder / job.name).write_text("stale", encoding="utf-8")
    process = _Process([0])
    with pytest.raises(IfcExportError):
        _run(job, revit, tmp_path, process)
    assert not (job.folder / job.name).exists()


def test_describe_ifc_reads_what_the_file_states(tmp_path):
    path = tmp_path / "m.ifc"
    path.write_text(IFC_TEXT, encoding="utf-8")
    facts = describe_ifc(path)
    assert facts.schema == "IFC4"
    assert facts.view_definitions == ("ReferenceView_V1.2",)
    assert dict(facts.quantity_sets) == {
        "Qto_SlabBaseQuantities": 1,
        "Qto_WallBaseQuantities": 2,
    }
    assert facts.size_bytes == path.stat().st_size


def test_describe_ifc_refuses_a_missing_or_foreign_file(tmp_path):
    with pytest.raises(IfcExportError, match="not found"):
        describe_ifc(tmp_path / "none.ifc")
    other = tmp_path / "x.ifc"
    other.write_text("nope\n", encoding="utf-8")
    with pytest.raises(IfcExportError, match="not an IFC"):
        describe_ifc(other)


def test_describe_ifc_of_a_header_without_a_schema(tmp_path):
    path = tmp_path / "h.ifc"
    path.write_text("ISO-10303-21;\nHEADER;\nENDSEC;\n", encoding="utf-8")
    facts = describe_ifc(path)
    assert facts.schema == "" and facts.view_definitions == ()


def test_the_revit_executable_comes_from_the_declared_value(
    tmp_path, monkeypatch
):
    exe = tmp_path / "Revit.exe"
    assert revit_executable({"exe": str(exe)}) == exe
    monkeypatch.setenv("EPY_TEST_REVIT", str(exe))
    assert revit_executable({"exe": "", "exe_env": "EPY_TEST_REVIT"}) == exe


def test_a_missing_revit_executable_names_the_keys_to_set(monkeypatch):
    monkeypatch.delenv("EPY_TEST_REVIT", raising=False)
    with pytest.raises(IfcExportError) as raised:
        revit_executable(
            {"exe": "", "exe_env": "EPY_TEST_REVIT", "exe_glob": "x/none.exe"}
        )
    message = str(raised.value)
    assert "revit.exe" in message and "EPY_TEST_REVIT" in message
    assert "revit.exe_glob" in message


def test_the_public_names_are_declared():
    assert set(_ifc_export.__all__) >= {"export_ifc", "describe_ifc"}


def test_the_open_warnings_revit_recorded_are_reported(job, revit, tmp_path):
    work = tmp_path / "w"
    work.mkdir()
    (work / "journal.0001.txt").write_text(
        "  'Error Information:\n  '\"Can't make Extrusion.\"\n"
        "  'Error Resolution: Delete\n"
        "  'Error Information:\n  '\"Can't make Extrusion.\"\n"
        "  'Error Information:\n",
        encoding="utf-8",
    )
    assert recorded_warnings(work) == ("Can't make Extrusion.",)
    written = job.model.with_suffix(".ifc")
    process = _Process(
        [None],
        on_poll=lambda: written.write_text(IFC_TEXT, encoding="utf-8"),
    )
    result = _run(job, revit, tmp_path, process)
    assert result.warnings == ("Can't make Extrusion.",)
