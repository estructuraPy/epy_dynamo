"""The ``pipeline.epyson`` document and its validation.

The document is the single source of truth shared by the GUI, the
PowerShell orchestrator and the Dynamo nodes: it names the Revit model,
the export setup, the views (and the categories that isolate them), the
Civil 3D surfaces, the axis heuristic and the sampling parameters.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from epy_dynamo._config._loader import settings, template

CONFIG_ID = "pipeline"
SUPPORTED_METHODS = ("medial_axis", "slices", "pca", "manual", "explicit")


class ConfigError(ValueError):
    """A pipeline document could not be read or understood."""


@dataclass(frozen=True)
class ValidationReport:
    """Errors and warnings found in one pipeline document.

    Attributes:
        errors: Problems that stop the pipeline.
        warnings: Problems that only degrade the result.
    """

    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        """Whether no error was found."""
        return not self.errors


@dataclass
class ProjectConfig:
    """Where the model lives and where the pipeline writes."""

    name: str = "pipeline"
    root: str = ""
    source: str = ""
    model: str = ""
    reference_zip: str = ""
    reference_pdf: str = ""

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> ProjectConfig:
        """Build the section from its mapping, ignoring unknown keys."""
        data = data or {}
        return cls(
            name=str(data.get("name", "pipeline")),
            root=str(data.get("root", "")),
            source=str(data.get("source", "")),
            model=str(data.get("model", "")),
            reference_zip=str(data.get("reference_zip", "")),
            reference_pdf=str(data.get("reference_pdf", "")),
        )


@dataclass
class RevitView:
    """One 3D view exported to DWG."""

    name: str
    create: bool = True
    categories: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RevitView:
        """Build the view from its mapping, ignoring unknown keys."""
        return cls(
            name=str(data.get("name", "")),
            create=bool(data.get("create", True)),
            categories=[str(item) for item in data.get("categories", [])],
        )


@dataclass
class RevitConfig:
    """The Revit executable and the export setup."""

    exe: str = ""
    export_setup: str = ""
    shared_coords: bool = True
    views: list[RevitView] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> RevitConfig:
        """Build the section from its mapping, ignoring unknown keys."""
        data = data or {}
        return cls(
            exe=str(data.get("exe", "")),
            export_setup=str(data.get("export_setup", "")),
            shared_coords=bool(data.get("shared_coords", True)),
            views=[
                RevitView.from_dict(item)
                for item in data.get("views", [])
                if isinstance(item, dict)
            ],
        )


@dataclass
class CivilConfig:
    """The Civil 3D executable, surfaces and sampling."""

    exe: str = ""
    template: str = ""
    surface_road: str = "Carretera_Revit"
    surface_topo: str = "Topografia_Revit"
    normal_z_min: float = 0.02
    source_dwg: str = ""
    layer_axis: str = ""
    road_layer: str = "C-ROAD-____-OTLN"
    topo_layer: str = "C-TOPO-____-OTLN"
    axis_handle: str = ""
    surface_style: str = ""
    alignment_style: str = ""
    section_style: str = ""
    sample_interval: float = 10.0
    swath_left: float = 8.0
    swath_right: float = 8.0

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> CivilConfig:
        """Build the section from its mapping, ignoring unknown keys."""
        data = data or {}
        return cls(
            exe=str(data.get("exe", "")),
            template=str(data.get("template", "")),
            surface_road=str(data.get("surface_road", "Carretera_Revit")),
            surface_topo=str(data.get("surface_topo", "Topografia_Revit")),
            normal_z_min=float(data.get("normal_z_min", 0.02)),
            source_dwg=str(data.get("source_dwg", "")),
            layer_axis=str(data.get("layer_axis", "")),
            road_layer=str(data.get("road_layer", "C-ROAD-____-OTLN")),
            topo_layer=str(data.get("topo_layer", "C-TOPO-____-OTLN")),
            axis_handle=str(data.get("axis_handle", "")),
            surface_style=str(data.get("surface_style", "")),
            alignment_style=str(data.get("alignment_style", "")),
            section_style=str(data.get("section_style", "")),
            sample_interval=float(data.get("sample_interval", 10.0)),
            swath_left=float(data.get("swath_left", 8.0)),
            swath_right=float(data.get("swath_right", 8.0)),
        )


@dataclass
class AxisConfig:
    """How the vehicular axis is derived from the paved footprint."""

    material: str = "Adoquín A1"
    method: str = "medial_axis"
    smooth: int = 3
    simplify: float = 0.05
    min_aspect: float = 1.4
    manual_points: list[list[float]] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> AxisConfig:
        """Build the section from its mapping, ignoring unknown keys."""
        data = data or {}
        return cls(
            material=str(data.get("material", "Adoquín A1")),
            method=str(data.get("method", "medial_axis")),
            smooth=int(data.get("smooth", 3)),
            simplify=float(data.get("simplify", 0.05)),
            min_aspect=float(data.get("min_aspect", 1.4)),
            manual_points=[
                [float(point[0]), float(point[1])]
                for point in data.get("manual_points", [])
                if isinstance(point, (list, tuple)) and len(point) >= 2
            ],
        )


@dataclass
class StagesConfig:
    """Which stages the orchestrator runs."""

    revit: bool = True
    tin: bool = True
    sections: bool = True
    topografia: bool = False

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> StagesConfig:
        """Build the section from its mapping, ignoring unknown keys."""
        data = data or {}
        return cls(
            revit=bool(data.get("revit", True)),
            tin=bool(data.get("tin", True)),
            sections=bool(data.get("sections", True)),
            topografia=bool(data.get("topografia", False)),
        )


@dataclass
class PathsConfig:
    """Workspace-relative folders."""

    config: str = "stages/00_shared/config"
    scripts: str = "stages/00_shared/scripts"
    graphs: str = "stages"
    runners: str = "stages"
    out: str = "stages/00_runs/out"
    logs: str = "stages/00_runs/logs"

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> PathsConfig:
        """Build the section from its mapping, ignoring unknown keys."""
        data = data or {}
        return cls(
            config=str(data.get("config", "stages/00_shared/config")),
            scripts=str(data.get("scripts", "stages/00_shared/scripts")),
            graphs=str(data.get("graphs", "stages")),
            runners=str(data.get("runners", "stages")),
            out=str(data.get("out", "stages/00_runs/out")),
            logs=str(data.get("logs", "stages/00_runs/logs")),
        )


@dataclass
class CalibrationConfig:
    """Tolerances for the section calibration."""

    shape_tol: float = 0.02
    absolute_tol: float = 0.02
    station_step: float = 0.25
    around: float = 10.0

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> CalibrationConfig:
        """Build the section from its mapping, ignoring unknown keys."""
        data = data or {}
        return cls(
            shape_tol=float(data.get("shape_tol", 0.02)),
            absolute_tol=float(data.get("absolute_tol", 0.02)),
            station_step=float(data.get("station_step", 0.25)),
            around=float(data.get("around", 10.0)),
        )


@dataclass
class DynamoConfig:
    """Conexion con Autodesk Dynamo (grafos y runner)."""

    exe: str = ""
    graphs: str = "stages"
    headless: bool = True
    player: bool = False

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> DynamoConfig:
        """Build the Dynamo settings from a mapping."""
        data = data or {}
        return cls(
            exe=str(data.get("exe", "")),
            graphs=str(data.get("graphs", "stages")),
            headless=bool(data.get("headless", True)),
            player=bool(data.get("player", False)),
        )


@dataclass
class PipelineConfig:
    """One pipeline document."""

    project: ProjectConfig = field(default_factory=ProjectConfig)
    revit: RevitConfig = field(default_factory=RevitConfig)
    civil3d: CivilConfig = field(default_factory=CivilConfig)
    dynamo: DynamoConfig = field(default_factory=DynamoConfig)
    axis: AxisConfig = field(default_factory=AxisConfig)
    stages: StagesConfig = field(default_factory=StagesConfig)
    calibration: CalibrationConfig = field(default_factory=CalibrationConfig)
    paths: PathsConfig = field(default_factory=PathsConfig)
    version: str = "1.0.0"
    description: str = ""
    audit_status: str = "n_a"
    audit_notes: str = ""
    path: Path | None = field(default=None, repr=False, compare=False)

    @classmethod
    def from_document(
        cls, document: dict[str, Any], path: Path | None = None
    ) -> PipelineConfig:
        """Build a configuration from a parsed ``.epyson`` mapping."""
        if document.get("config_id") != CONFIG_ID:
            raise ConfigError("el documento no declara config_id='pipeline'")
        return cls(
            project=ProjectConfig.from_dict(document.get("project")),
            revit=RevitConfig.from_dict(document.get("revit")),
            civil3d=CivilConfig.from_dict(document.get("civil3d")),
            dynamo=DynamoConfig.from_dict(document.get("dynamo")),
            axis=AxisConfig.from_dict(document.get("axis")),
            stages=StagesConfig.from_dict(document.get("stages")),
            calibration=CalibrationConfig.from_dict(
                document.get("calibration")),
            paths=PathsConfig.from_dict(document.get("paths")),
            version=str(document.get("version", "1.0.0")),
            description=str(document.get("description", "")),
            audit_status=str(document.get("audit_status", "n_a")),
            audit_notes=str(document.get("audit_notes", "")),
            path=path,
        )

    @property
    def workspace_root(self) -> Path:
        """Return the pipeline folder: config, scripts, graphs, output."""
        if self.project.root:
            return Path(self.project.root).expanduser()
        if self.path is not None:
            return self.path.resolve().parent.parent
        return Path.cwd()

    @property
    def source_root(self) -> Path:
        """Return the folder that holds the Revit model."""
        if self.project.source:
            return Path(self.project.source).expanduser()
        return self.workspace_root

    @property
    def model_path(self) -> Path:
        """Return the resolved Revit model file."""
        model = Path(self.project.model).expanduser()
        if model.is_absolute():
            return model
        return self.source_root / model

    @property
    def config_path(self) -> Path:
        """Return the document path, defaulting inside the workspace."""
        if self.path is not None:
            return self.path
        return self.workspace_root / self.paths.config / "pipeline.epyson"

    def folder(self, name: str) -> Path:
        """Return one workspace folder by its ``paths`` key."""
        return self.workspace_root / str(getattr(self.paths, name))

    def to_document(self) -> dict[str, Any]:
        """Return the JSON-ready mapping written to ``.epyson``."""
        document = {
            "config_id": CONFIG_ID,
            "version": self.version,
            "description": self.description,
            "audit_status": self.audit_status,
            "audit_notes": self.audit_notes,
            "references": {"entries": []},
            "project": {
                "name": self.project.name,
                "root": self.project.root,
                "source": self.project.source,
                "model": self.project.model,
                "reference_zip": self.project.reference_zip,
                "reference_pdf": self.project.reference_pdf,
            },
            "revit": {
                "exe": self.revit.exe,
                "export_setup": self.revit.export_setup,
                "shared_coords": self.revit.shared_coords,
                "views": [
                    {
                        "name": view.name,
                        "create": view.create,
                        "categories": list(view.categories),
                    }
                    for view in self.revit.views
                ],
            },
            "civil3d": {
                "exe": self.civil3d.exe,
                "template": self.civil3d.template,
                "surface_road": self.civil3d.surface_road,
                "surface_topo": self.civil3d.surface_topo,
                "normal_z_min": self.civil3d.normal_z_min,
                "source_dwg": self.civil3d.source_dwg,
                "layer_axis": self.civil3d.layer_axis,
                "road_layer": self.civil3d.road_layer,
                "topo_layer": self.civil3d.topo_layer,
                "axis_handle": self.civil3d.axis_handle,
                "surface_style": self.civil3d.surface_style,
                "alignment_style": self.civil3d.alignment_style,
                "section_style": self.civil3d.section_style,
                "sample_interval": self.civil3d.sample_interval,
                "swath_left": self.civil3d.swath_left,
                "swath_right": self.civil3d.swath_right,
            },
            "dynamo": {
                "exe": self.dynamo.exe,
                "graphs": self.dynamo.graphs,
                "headless": self.dynamo.headless,
                "player": self.dynamo.player,
            },
            "axis": {
                "material": self.axis.material,
                "method": self.axis.method,
                "smooth": self.axis.smooth,
                "simplify": self.axis.simplify,
                "min_aspect": self.axis.min_aspect,
                "manual_points": [
                    list(point) for point in self.axis.manual_points
                ],
            },
            "stages": {
                "revit": self.stages.revit,
                "tin": self.stages.tin,
                "sections": self.stages.sections,
                "topografia": self.stages.topografia,
            },
            "calibration": {
                "shape_tol": self.calibration.shape_tol,
                "absolute_tol": self.calibration.absolute_tol,
                "station_step": self.calibration.station_step,
                "around": self.calibration.around,
            },
            "paths": {
                "config": self.paths.config,
                "scripts": self.paths.scripts,
                "graphs": self.paths.graphs,
                "runners": self.paths.runners,
                "out": self.paths.out,
                "logs": self.paths.logs,
            },
        }
        return document

    def save(self, path: str | Path | None = None) -> Path:
        """Write the document and return its path."""
        target = Path(path) if path else self.config_path
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(self.to_document(), ensure_ascii=False, indent=2)
        target.write_text(payload + "\n", encoding="utf-8")
        self.path = target
        return target

    def validate(self) -> ValidationReport:
        """Return the problems that would stop or degrade a run."""
        errors: list[str] = []
        warnings: list[str] = []
        if not self.project.model:
            errors.append("falta el nombre del modelo de Revit")
        elif not self.model_path.is_file():
            errors.append(f"no existe el modelo: {self.model_path}")
        if not self.revit.export_setup:
            errors.append(
                "falta el nombre de la configuración de exportación"
            )
        if not self.revit.views:
            errors.append("no hay vistas configuradas para exportar")
        if not self.revit.exe or not Path(self.revit.exe).is_file():
            warnings.append(f"no se encuentra Revit: {self.revit.exe}")
        if not self.civil3d.exe or not Path(self.civil3d.exe).is_file():
            warnings.append(f"no se encuentra Civil 3D: {self.civil3d.exe}")
        if not self.civil3d.surface_road:
            errors.append("falta el nombre de la superficie de carretera")
        if not self.civil3d.surface_topo:
            errors.append("falta el nombre de la superficie de topografía")
        if self.civil3d.surface_road == self.civil3d.surface_topo:
            errors.append("las dos superficies comparten el mismo nombre")
        if self.axis.method not in SUPPORTED_METHODS:
            errors.append(
                f"método de eje desconocido: {self.axis.method}; "
                f"use uno de {', '.join(SUPPORTED_METHODS)}"
            )
        if self.axis.method == "manual" and len(self.axis.manual_points) < 2:
            errors.append("el eje manual necesita al menos dos puntos")
        if self.axis.method != "manual" and not self.axis.material:
            warnings.append(
                "sin material de adoquín se usará el borde de la TIN"
            )
        if self.civil3d.source_dwg:
            source = Path(self.civil3d.source_dwg).expanduser()
            if not source.is_absolute():
                source = self.workspace_root / source
            if not source.is_file():
                errors.append(f"no existe el DWG fuente: {source}")
        if self.axis.method == "explicit" and not (
            self.civil3d.layer_axis or self.civil3d.axis_handle
        ):
            errors.append("el eje explicito necesita capa o handle")
        if self.civil3d.sample_interval <= 0:
            errors.append("el intervalo de estaciones debe ser positivo")
        if self.civil3d.swath_left <= 0 or self.civil3d.swath_right <= 0:
            errors.append("las bandas de muestreo deben ser positivas")
        if not (self.stages.revit or self.stages.tin or self.stages.sections):
            warnings.append("todas las etapas están desactivadas")
        names = [view.name for view in self.revit.views]
        if len(names) != len(set(names)):
            warnings.append("hay nombres de vista repetidos")
        if len({self.civil3d.surface_road, self.civil3d.surface_topo}) != 2:
            warnings.append("las superficies deberían tener nombres únicos")
        return ValidationReport(errors=errors, warnings=warnings)


def _default_source() -> Path:
    """Return the conventional project folder for this machine."""
    home = Path(os.environ.get("USERPROFILE", str(Path.home())))
    candidate = home / "workspace" / "estructuraPy" / "dynamo"
    return candidate if candidate.is_dir() else Path.cwd()


def default_pipeline() -> PipelineConfig:
    """Return the bundled document with this machine's folders filled in."""
    document = template()
    source = _default_source()
    root = source / "pipeline"
    document["project"]["root"] = str(root)
    document["project"]["source"] = str(source)
    models = sorted(source.glob("*.rvt"))
    if models:
        document["project"]["model"] = models[0].name
    return PipelineConfig.from_document(
        document, path=root / "config" / "pipeline.epyson"
    )


def open_config(path: str | Path) -> PipelineConfig:
    """Read a ``.epyson`` pipeline document from disk."""
    target = Path(path)
    try:
        document = json.loads(target.read_text(encoding="utf-8-sig"))
    except OSError as exc:
        raise ConfigError(f"no se pudo leer {target}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise ConfigError(f"{target} no es JSON válido: {exc}") from exc
    if not isinstance(document, dict):
        raise ConfigError(f"{target} debe contener un objeto JSON")
    return PipelineConfig.from_document(document, path=target)


def settings_document() -> dict[str, Any]:
    """Return the bundled application settings (used by the window)."""
    return settings()


