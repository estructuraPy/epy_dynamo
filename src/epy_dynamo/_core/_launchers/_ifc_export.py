"""Export a Revit model to IFC by running a Dynamo graph in headless Revit.

The launcher writes a job document, a Revit journal that starts Dynamo on the
bundled graph in automation mode, starts Revit with that journal and waits for
the result file the graph writes. The graph (``_config/_graphs``) uses the
opened model and calls ``Document.Export`` with ``IFCExportOptions``. Only the
Revit process this module starts is ever stopped, by its process id.
"""

from __future__ import annotations

import json
import os
import subprocess
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from epy_dynamo._core._schemas._config import _detected_exe

__all__ = [
    "GRAPH_FILE",
    "IfcExportError",
    "IfcExportJob",
    "IfcExportResult",
    "JOB_ENV",
    "export_ifc",
    "journal_text",
    "revit_executable",
    "write_job",
]

GRAPH_FILE = (
    Path(__file__).resolve().parents[2]
    / "_config"
    / "_graphs"
    / "revit_export_ifc.dyn"
)
JOB_ENV = "EPY_DYNAMO_JOB"
_JOURNAL_DATA_KEYS = 5
_JOURNAL_HEADER = (
    "'C 01-Jan-2026 00:00:00.000;  started recording journal file\n"
    "' Build: 20250908_1515(x64)\n"
    "' Branch: RELEASE_2026.3\n"
    "' Release: 2026.3"
)


class IfcExportError(RuntimeError):
    """The IFC export could not be started or did not finish."""


@dataclass(frozen=True)
class IfcExportJob:
    """What to export and how.

    Attributes:
        model: The Revit model to open (a copy, never the original).
        folder: Folder that receives the IFC.
        name: File name of the IFC, with extension.
        ifc_version: Member name of ``Autodesk.Revit.DB.IFCVersion`` (for
            example ``IFC4RV`` for the IFC4 Reference View).
        base_quantities: Whether to write the base quantity sets.
        options: Extra exporter options passed to ``AddOption`` by name.
    """

    model: Path
    folder: Path
    name: str
    ifc_version: str
    base_quantities: bool
    options: Mapping[str, str]


@dataclass(frozen=True)
class IfcExportResult:
    """The outcome the graph reported."""

    ok: bool
    detail: str
    file: Path | None
    seconds: float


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


def write_job(job: IfcExportJob, job_path: Path, result_path: Path) -> Path:
    """Write the job document the graph reads and return its path."""
    document: dict[str, Any] = {
        "model": str(job.model),
        "folder": str(job.folder),
        "name": job.name,
        "ifc_version": job.ifc_version,
        "base_quantities": job.base_quantities,
        "options": dict(job.options),
        "result": str(result_path),
    }
    job_path.write_text(
        json.dumps(document, ensure_ascii=False), encoding="utf-8"
    )
    return job_path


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


def journal_text(graph: Path, model: Path) -> str:
    """Return the Revit journal that runs ``graph`` in Dynamo automation.

    EXPERIMENTAL: the replay sequence is unproven until a run produces an IFC.
    """
    data = [
        ("dynPath", str(graph)),
        ("dynShowUI", "false"),
        ("dynAutomation", "true"),
        ("dynPathExecute", "true"),
        ("dynModelShutDown", "true"),
    ]
    pairs = ", ".join(f'"{key}", "{value}"' for key, value in data)
    return (
        f"{_JOURNAL_HEADER}\n"
        "Dim Jrn\n"
        "Set Jrn = CrsJournalScript\n"
        f"{_JOURNAL_PRELUDE}"
        'Jrn.Command "Ribbon", '
        '"Open an existing project , ID_REVIT_FILE_OPEN"\n'
        f'Jrn.Data "File Name", "IDOK", "{model}"\n'
        'Jrn.Data "WorksetConfig", "Custom", 0\n'
        'Jrn.RibbonEvent "TabActivated:Add-Ins"\n'
        'Jrn.Command "Ribbon", '
        '"Launch Dynamo , ID_VISUAL_PROGRAMMING_DYNAMO"\n'
        'Jrn.Data "APIStringStringMapJournalData", '
        f"{_JOURNAL_DATA_KEYS}, {pairs}\n"
    )


def export_ifc(
    job: IfcExportJob,
    *,
    revit_exe: Path,
    workdir: Path,
    timeout_s: float,
    poll_s: float = 5.0,
    graph: Path = GRAPH_FILE,
    start: Callable[..., subprocess.Popen[Any]] = subprocess.Popen,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> IfcExportResult:
    """Run the export and wait up to ``timeout_s`` seconds for the result.

    Raises:
        IfcExportError: ``revit_exe``, the model or the graph is missing, or
            Revit ends or the ceiling is reached before a result appears.
    """
    for label, path in (
        ("Revit", revit_exe),
        ("model", job.model),
        ("graph", graph),
    ):
        if not path.is_file():
            raise IfcExportError(f"{label} not found: {path}")
    workdir.mkdir(parents=True, exist_ok=True)
    job.folder.mkdir(parents=True, exist_ok=True)
    result_path = workdir / "ifc_export.result.json"
    result_path.unlink(missing_ok=True)
    job_path = write_job(job, workdir / "ifc_export.job.json", result_path)
    journal = workdir / "ifc_export.journal.txt"
    journal.write_text(journal_text(graph, job.model), encoding="utf-8")
    environment = {JOB_ENV: str(job_path)}
    began = clock()
    process = start(
        [str(revit_exe), str(journal)], env=_environment(environment)
    )
    try:
        while not result_path.is_file():
            if process.poll() is not None:
                raise IfcExportError(
                    "Revit ended before the export reported a result"
                )
            if clock() - began > timeout_s:
                raise IfcExportError(f"no result within {timeout_s:.0f} s")
            sleep(poll_s)
        report = json.loads(result_path.read_text(encoding="utf-8"))
    finally:
        _stop(process)
    return _verified(report, began, clock)


def _verified(
    report: Mapping[str, Any], began: float, clock: Callable[[], float]
) -> IfcExportResult:
    """Return the result; a success without its IFC file is a named failure.

    A failed export never leaves a partial file behind.
    """
    produced = Path(report["file"]) if report.get("file") else None
    detail = str(report.get("detail", ""))
    ok = bool(report.get("ok"))
    if ok and (produced is None or not produced.is_file()):
        ok = False
        detail = f"export reported success but no IFC file exists: {produced}"
    if not ok and produced is not None:
        produced.unlink(missing_ok=True)
        produced = None
    return IfcExportResult(
        ok=ok, detail=detail, file=produced, seconds=clock() - began
    )


def _environment(extra: Mapping[str, str]) -> dict[str, str]:
    """Return the current environment plus ``extra``."""
    return {**os.environ, **extra}


def _stop(process: subprocess.Popen[Any]) -> None:
    """Stop the process this module started, by its handle."""
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=60)
        except subprocess.TimeoutExpired:
            process.kill()
