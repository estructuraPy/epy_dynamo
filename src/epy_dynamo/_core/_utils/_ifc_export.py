"""Export a Revit model to IFC by replaying Revit's own export command.

The launcher writes a Revit journal that opens the model, runs the
"Export to IFC" command and chooses one named export setup in its dialog.
The setup carries the IFC version, the view definition and the base
quantities, so they are the ones Revit declares for that name; the written
file states them in its header and :func:`describe_ifc` reads them back.
Revit writes the IFC beside the model; the launcher moves it to the job
folder. Only the Revit process this module starts is ever stopped, by its
process handle.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from epy_dynamo._core._schemas._config import _detected_exe

__all__ = [
    "IfcExportError",
    "IfcExportJob",
    "IfcExportResult",
    "IfcFacts",
    "describe_ifc",
    "export_ifc",
    "recorded_warnings",
    "replay_journal_text",
    "revit_executable",
]

_JOURNAL_HEADER = (
    "'C 01-Jan-2026 00:00:00.000;  started recording journal file\n"
    "' Build: 20250908_1515(x64)\n"
    "' Branch: RELEASE_2026.3\n"
    "' Release: 2026.3"
)
_JOURNAL_PRELUDE = "".join(
    f'Jrn.Directive "{name}", {value}\n'
    for name, value in (
        ("CategoryDisciplineFilter", "-1"),
        ("DisciplineOption", "32253"),
        ("AllowLinkSelection", "1"),
        ("AllowFaceSelection", "0"),
        ("AllowUnderlaySelection", "0"),
        ("AllowPinnedSelection", "1"),
        ("ActivateControlsEnabled", "0"),
        ("ShowMakeElementEditableControls", "0"),
        ("ThinLinesEnabled", "0"),
    )
)
_VIEW = re.compile(r"ViewDefinition \[([^\]]*)\]")
_SCHEMA = re.compile(r"FILE_SCHEMA\(\('([^']*)'")
_QUANTITY = re.compile(r"'(Qto_[A-Za-z]+)'")
_HEADER_END = "ENDSEC;"
_WARNING_MARK = "Error Information:"


class IfcExportError(RuntimeError):
    """The IFC export could not be started or did not finish."""


@dataclass(frozen=True)
class IfcExportJob:
    """What to export and how.

    Attributes:
        model: The Revit model to open (a copy, never the original).
        folder: Folder that receives the IFC.
        name: File name of the IFC, with extension.
        setup_index: Position of the export setup in the "Export IFC"
            dialog list.
        setup_name: Name of that setup, for example ``IFC4 Reference View
            [Structural]``.
        open_warnings: Warnings Revit reports while upgrading or opening
            the model; an older model raises an "Error dialog" that the
            journal must answer, so a count above zero adds that answer.
        task_answers: ``(prompt, button id)`` pairs for task dialogs Revit
            raises while opening, for example a missing linked file; each
            is answered in the journal and reported in the result detail.
    """

    model: Path
    folder: Path
    name: str
    setup_index: int
    setup_name: str
    open_warnings: int = 0
    task_answers: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class IfcExportResult:
    """The outcome of one export.

    ``warnings`` holds the texts of the open-time warnings Revit reported in
    the journal it recorded, so they are reported and never dismissed
    silently.
    """

    ok: bool
    detail: str
    file: Path | None
    seconds: float
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class IfcFacts:
    """What an IFC file states about itself, read from its text.

    Attributes:
        schema: The ``FILE_SCHEMA`` entry, for example ``IFC4``.
        view_definitions: The ``ViewDefinition`` entries of the header.
        quantity_sets: Count of each ``Qto_*`` quantity set in the data.
        size_bytes: File size.
    """

    schema: str
    view_definitions: tuple[str, ...]
    quantity_sets: Mapping[str, int]
    size_bytes: int


def revit_executable(revit_section: Mapping[str, Any]) -> Path:
    """Resolve the Revit executable from the ``revit`` section.

    A declared ``exe`` wins, then the variable named by ``exe_env``,
    then the newest match of ``exe_glob`` under Program Files.

    Raises:
        IfcExportError: none of the three finds an executable; the message
            names the section keys to set.
    """
    found = _detected_exe(dict(revit_section))
    if not found:
        raise IfcExportError(
            "Revit executable not found: set revit.exe in pipeline.epyson, "
            "or the variable named by revit.exe_env "
            f"({revit_section.get('exe_env', '')!r}), or make revit.exe_glob "
            f"({revit_section.get('exe_glob', '')!r}) match an install"
        )
    return Path(found)


def replay_journal_text(job: IfcExportJob) -> str:
    """Return the Revit journal that replays the interactive IFC export."""
    answer = (
        'Jrn.Data "Error dialog", '
        f'"0 failures, 0 errors, {job.open_warnings} warnings"\n'
        'Jrn.PushButton "Modal , Autodesk Revit 2026 , '
        'Dialog_Revit_DocWarnDialog", "OK, IDOK"\n'
        if job.open_warnings
        else ""
    )
    answers = "".join(
        f'Jrn.Data "TaskDialogResult", "{_vbs(prompt)}", "<unknown>", '
        f'"{button}"\n'
        for prompt, button in job.task_answers
    )
    return (
        f"{_JOURNAL_HEADER}\n"
        "Dim Jrn\n"
        "Set Jrn = CrsJournalScript\n"
        f"{_JOURNAL_PRELUDE}"
        'Jrn.Command "Ribbon", '
        '"Open an existing project , ID_REVIT_FILE_OPEN"\n'
        f'Jrn.Data "File Name", "IDOK", "{job.model}"\n'
        'Jrn.Data "WorksetConfig", "Custom", 0\n'
        f"{answer}"
        f"{answers}"
        'Jrn.Command "Ribbon", "Export to IFC (Industry Foundation Classes) '
        'file format , ID_EXPORT_IFC"\n'
        'Jrn.AddInEvent "AddInJournaling", '
        '"WpfWindow(,Export IFC).WpfComboBox(0,currentSelectedSetup)'
        f'.Select({job.setup_index},{job.setup_name})"\n'
        'Jrn.AddInEvent "AddInJournaling", '
        '"WpfWindow(,Export IFC).WpfButton(0,buttonNext).Click()"\n'
    )


def _vbs(text: str) -> str:
    """Return ``text`` as the body of a VBScript string literal.

    Line breaks become ``vbLf`` concatenations, as Revit records them.
    """
    return text.replace('"', '""').replace("\n", '" & vbLf & "')


def describe_ifc(path: Path) -> IfcFacts:
    """Read the schema, view definitions and quantity sets an IFC states.

    Raises:
        IfcExportError: the file is missing or is not an IFC STEP file.
    """
    if not path.is_file():
        raise IfcExportError(f"IFC file not found: {path}")
    schema = ""
    views: list[str] = []
    quantities: dict[str, int] = {}
    in_header = True
    with path.open(encoding="utf-8", errors="replace") as handle:
        if not handle.readline().startswith("ISO-10303-21"):
            raise IfcExportError(f"not an IFC STEP file: {path}")
        for line in handle:
            if in_header:
                views.extend(_VIEW.findall(line))
                found = _SCHEMA.search(line)
                schema = found.group(1) if found else schema
                in_header = not line.startswith(_HEADER_END)
                continue
            for name in _QUANTITY.findall(line):
                quantities[name] = quantities.get(name, 0) + 1
    return IfcFacts(
        schema=schema,
        view_definitions=tuple(views),
        quantity_sets=dict(sorted(quantities.items())),
        size_bytes=path.stat().st_size,
    )


def export_ifc(
    job: IfcExportJob,
    *,
    revit_exe: Path,
    workdir: Path,
    timeout_s: float,
    poll_s: float = 5.0,
    start: Callable[..., subprocess.Popen[Any]] = subprocess.Popen,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> IfcExportResult:
    """Run the export and wait up to ``timeout_s`` seconds for the IFC.

    A failure never leaves a partial file in the job folder.

    Raises:
        IfcExportError: ``revit_exe`` or the model is missing, or Revit
            ends or the ceiling is reached before the file is complete.
    """
    for label, path in (("Revit", revit_exe), ("model", job.model)):
        if not path.is_file():
            raise IfcExportError(f"{label} not found: {path}")
    workdir.mkdir(parents=True, exist_ok=True)
    job.folder.mkdir(parents=True, exist_ok=True)
    target = job.folder / job.name
    written = job.model.with_suffix(".ifc")
    target.unlink(missing_ok=True)
    written.unlink(missing_ok=True)
    journal = workdir / "ifc_export.journal.txt"
    journal.write_text(replay_journal_text(job), encoding="utf-8")
    began = clock()
    process = start([str(revit_exe), str(journal)], env=dict(os.environ))
    sizes: list[int] = []
    try:
        while not _complete(written, sizes):
            if process.poll() is not None:
                raise IfcExportError("Revit ended before the IFC was written")
            if clock() - began > timeout_s:
                raise IfcExportError(f"no IFC within {timeout_s:.0f} s")
            sleep(poll_s)
    except IfcExportError:
        written.unlink(missing_ok=True)
        raise
    finally:
        _stop(process)
    shutil.move(str(written), str(target))
    return IfcExportResult(
        ok=True,
        detail=(
            f"replayed setup {job.setup_name}"
            + "".join(
                f"; answered '{prompt.splitlines()[0]}'"
                for prompt, _ in job.task_answers
            )
        ),
        file=target,
        seconds=clock() - began,
        warnings=recorded_warnings(workdir),
    )


def recorded_warnings(workdir: Path) -> tuple[str, ...]:
    """Return the warning texts Revit wrote in the journals of ``workdir``."""
    found: list[str] = []
    for journal in sorted(workdir.glob("journal.*.txt")):
        lines = journal.read_text(encoding="utf-8", errors="replace")
        rows = lines.splitlines()
        for index, row in enumerate(rows[:-1]):
            if row.strip().lstrip("'").strip() == _WARNING_MARK:
                text = rows[index + 1].strip().lstrip("'").strip().strip('"')
                if text and text not in found:
                    found.append(text)
    return tuple(found)


def _complete(written: Path, sizes: list[int]) -> bool:
    """Return True once ``written`` exists and kept its size between polls."""
    sizes.append(written.stat().st_size if written.is_file() else -1)
    return len(sizes) > 1 and sizes[-1] > 0 and sizes[-1] == sizes[-2]


def _stop(process: subprocess.Popen[Any]) -> None:
    """Stop the process this module started, by its handle."""
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=60)
        except subprocess.TimeoutExpired:
            process.kill()
