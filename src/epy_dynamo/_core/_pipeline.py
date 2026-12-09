"""Run the pipeline workspace and verify what it produced.

The GUI never builds surfaces itself: it writes the ``pipeline.epyson``
document, launches ``scripts/run_pipeline.ps1`` and reads back the
reports the runners write. That keeps one source of truth and lets the
same pipeline be run from a terminal or from ePy Studio.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from epy_dynamo._core._config import PipelineConfig

__all__ = [
    "CIVIL_DWG",
    "Check",
    "PipelineError",
    "PipelineRunner",
    "SECTIONS_REPORT",
    "TIN_REPORT",
    "VerifyResult",
    "safe_name",
]

CIVIL_DWG = "Civil3D_TIN.dwg"
TIN_REPORT = "tin.report.json"
SECTIONS_REPORT = "sections.report.json"
LAST_RUN = "last_run.json"
REVIT_DLL = (
    Path("01_revit") / "runners" / "revit" / "bin"
    / "RevitExportRunner.dll"
)
CIVIL_DLL = (
    Path("03_tin") / "runners" / "civil3d" / "bin"
    / "Civil3DTinRunner.dll"
)
GRAPH_REVIT = (
    Path("01_revit") / "graphs" / "01_revit_export"
    / "Revit_Export_DWG.dyn"
)
GRAPH_CIVIL = (
    Path("03_tin") / "graphs" / "02_civil3d_tin"
    / "Civil3D_Build_TIN.dyn"
)
PROBE_DLL = (
    Path("stages")
    / "00_shared"
    / "tools"
    / "GeometryProbe"
    / "bin"
    / "Release"
    / "EpyGeometryProbe.dll"
)
AXIS_SCRIPT = Path("stages") / "02_eje" / "scripts" / "derive_axis.py"


class PipelineError(RuntimeError):
    """The pipeline could not be started or verified."""


def safe_name(name: str) -> str:
    """Return a file-system safe version of a Revit view name."""
    cleaned = "".join(
        char if char.isalnum() or char in " .-_()" else "_" for char in name
    ).strip()
    return cleaned or "vista"


@dataclass(frozen=True)
class Check:
    """One prerequisite, and whether it is satisfied."""

    key: str
    label: str
    ok: bool
    detail: str = ""


@dataclass
class VerifyResult:
    """What verification found after a run."""

    ok: bool
    summary: str
    details: list[Check] = field(default_factory=list)
    report: dict[str, Any] = field(default_factory=dict)


class PipelineRunner:
    """One workspace: its document, its script and its outputs."""

    def __init__(self, config: PipelineConfig) -> None:
        """Bind the runner to a configuration."""
        self.config = config

    @property
    def root(self) -> Path:
        """Return the workspace root."""
        return self.config.workspace_root

    @property
    def script(self) -> Path:
        """Return the orchestrator script."""
        return self.config.folder("scripts") / "run_pipeline.ps1"

    @property
    def out_dir(self) -> Path:
        """Return the output folder."""
        return self.config.folder("out")

    @property
    def logs_dir(self) -> Path:
        """Return the log folder."""
        return self.config.folder("logs")

    def _runner(self, relative: Path) -> Path:
        return self.config.folder("runners") / relative

    def _graph(self, relative: Path) -> Path:
        return self.config.folder("graphs") / relative

    def checks(self) -> list[Check]:
        """Return every prerequisite the workspace needs."""
        model = self.config.model_path
        revit_exe = (
            Path(self.config.revit.exe) if self.config.revit.exe else None
        )
        civil_exe = (
            Path(self.config.civil3d.exe) if self.config.civil3d.exe else None
        )
        checks = [
            Check("powershell", "PowerShell", self._powershell() is not None),
            Check(
                "script",
                "run_pipeline.ps1",
                self.script.is_file(),
                str(self.script),
            ),
            Check("model", "Modelo .rvt", model.is_file(), str(model)),
            Check(
                "revit",
                "Revit 2026",
                bool(revit_exe and revit_exe.is_file()),
                str(revit_exe or ""),
            ),
            Check(
                "civil3d",
                "Civil 3D 2027",
                bool(civil_exe and civil_exe.is_file()),
                str(civil_exe or ""),
            ),
            Check(
                "revit_runner",
                "Runner Revit",
                self._runner(REVIT_DLL).is_file(),
                str(self._runner(REVIT_DLL)),
            ),
            Check(
                "civil_runner",
                "Runner Civil 3D",
                self._runner(CIVIL_DLL).is_file(),
                str(self._runner(CIVIL_DLL)),
            ),
            Check(
                "graph_revit",
                "Grafo Revit",
                self._graph(GRAPH_REVIT).is_file(),
                str(self._graph(GRAPH_REVIT)),
            ),
            Check(
                "graph_civil",
                "Grafo Civil 3D",
                self._graph(GRAPH_CIVIL).is_file(),
                str(self._graph(GRAPH_CIVIL)),
            ),
            Check(
                "geometry_probe",
                "Sonda de geometría",
                (self.root / PROBE_DLL).is_file(),
                str(self.root / PROBE_DLL),
            ),
            Check(
                "axis_script",
                "derive_axis.py",
                (self.root / AXIS_SCRIPT).is_file(),
                str(self.root / AXIS_SCRIPT),
            ),
        ]
        return checks

    def missing(self) -> list[Check]:
        """Return the prerequisites that are not satisfied."""
        return [check for check in self.checks() if not check.ok]

    def _powershell(self) -> str | None:
        for name in ("pwsh", "powershell"):
            found = shutil.which(name)
            if found:
                return found
        return None

    def command(self, stage: str = "all") -> list[str]:
        """Return the argv that runs one stage or the whole pipeline."""
        shell = self._powershell()
        if shell is None:
            raise PipelineError("no se encontró PowerShell")
        if not self.script.is_file():
            raise PipelineError(
                f"falta el orquestador: {self.script}. Instale el workspace "
                f"del pipeline o ejecute la app desde su carpeta."
            )
        return [
            shell,
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(self.script),
            "-Config",
            str(self.config.config_path),
            "-Stage",
            stage,
        ]

    def run(
        self,
        stage: str = "all",
        on_line: Callable[[str], None] | None = None,
    ) -> int:
        """Run the orchestrator, forwarding each output line to a callback."""
        command = self.command(stage)
        env = dict(os.environ)
        env.setdefault("PYTHONIOENCODING", "utf-8")
        env["EPY_DYNAMO"] = "1"
        try:
            process = subprocess.Popen(
                command,
                cwd=str(self.root),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=env,
            )
        except OSError as exc:
            raise PipelineError(
                f"no se pudo ejecutar el pipeline: {exc}"
            ) from exc
        assert process.stdout is not None
        for line in process.stdout:
            if on_line is not None:
                on_line(line.rstrip("\r\n"))
        return process.wait()

    def verify(self) -> VerifyResult:
        """Check the reports and the files a completed run should produce."""
        details: list[Check] = []
        report_path = self.logs_dir / LAST_RUN
        report: dict[str, Any] = {}
        if report_path.is_file():
            try:
                report = json.loads(
                    report_path.read_text(encoding="utf-8-sig")
                )
            except (OSError, json.JSONDecodeError) as exc:
                details.append(
                    Check("report", "last_run.json", False, str(exc))
                )
                report = {}
            else:
                details.append(
                    Check("report", "last_run.json", True, str(report_path))
                )
        else:
            details.append(
                Check(
                    "report",
                    "last_run.json",
                    False,
                    "sin corrida registrada",
                )
            )

        stages = report.get("stages", {}) if isinstance(report, dict) else {}
        stages = stages if isinstance(stages, dict) else {}
        run_stage = (
            str(report.get("stage", "all"))
            if isinstance(report, dict)
            else "all"
        )
        wanted = {
            "revit": {"revit"},
            "tin": {"tin"},
            "sections": {"tin", "sections"},
            "all": {"revit", "tin", "sections"},
        }.get(run_stage, {"revit", "tin", "sections"})

        for name, enabled in (
            ("revit", self.config.stages.revit),
            ("tin", self.config.stages.tin),
            ("sections", self.config.stages.sections),
        ):
            if not enabled or name not in wanted:
                continue
            entry = stages.get(name, {})
            ok = bool(isinstance(entry, dict) and entry.get("ok"))
            details.append(
                Check(
                    f"stage:{name}",
                    f"etapa {name}",
                    ok,
                    (
                        str(entry.get("detail", ""))
                        if isinstance(entry, dict)
                        else ""
                    ),
                )
            )

        if self.config.stages.revit and "revit" in wanted:
            for view in self.config.revit.views:
                target = self.out_dir / f"{safe_name(view.name)}.dwg"
                details.append(
                    Check(
                        f"dwg:{view.name}",
                        f"DWG {view.name}",
                        target.is_file() and target.stat().st_size > 0,
                        str(target),
                    )
                )

        if self.config.stages.tin and "tin" in wanted:
            target = self.out_dir / CIVIL_DWG
            details.append(
                Check(
                    "civil_dwg",
                    CIVIL_DWG,
                    target.is_file() and target.stat().st_size > 0,
                    str(target),
                )
            )
            report_file = self.out_dir / TIN_REPORT
            details.append(
                Check(
                    "tin_report",
                    TIN_REPORT,
                    report_file.is_file(),
                    str(report_file),
                )
            )

        if self.config.stages.sections and "sections" in wanted:
            report_file = self.out_dir / SECTIONS_REPORT
            details.append(
                Check(
                    "sections_report",
                    SECTIONS_REPORT,
                    report_file.is_file(),
                    str(report_file),
                )
            )

        failed = [check for check in details if not check.ok]
        ok = not failed
        if ok:
            summary = "todas las salidas verificadas"
        else:
            summary = (
                f"{len(failed)} de {len(details)} comprobaciones fallaron: "
                + ", ".join(check.label for check in failed[:4])
            )
            if len(failed) > 4:
                summary += "â€¦"
        return VerifyResult(
            ok=ok, summary=summary, details=details, report=report
        )

    def read_report(self, name: str) -> dict[str, Any]:
        """Read one JSON report from the output folder."""
        target = self.out_dir / name
        if not target.is_file():
            raise PipelineError(f"no existe el reporte: {target}")
        try:
            data = json.loads(target.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError) as exc:
            raise PipelineError(f"reporte ilegible {target}: {exc}") from exc
        if not isinstance(data, dict):
            raise PipelineError(f"{target} debe contener un objeto JSON")
        return data

    def open_output(self) -> None:
        """Reveal the output folder in the platform file manager."""
        target = self.out_dir
        target.mkdir(parents=True, exist_ok=True)
        if sys.platform.startswith("win"):
            os.startfile(str(target))  # type: ignore[attr-defined]
            return
        opener = "open" if sys.platform == "darwin" else "xdg-open"
        subprocess.Popen([opener, str(target)])

