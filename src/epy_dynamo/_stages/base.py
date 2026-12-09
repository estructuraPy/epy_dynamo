"""Utilidades comunes de las etapas: rutas, estado y resultados."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from epy_dynamo._core._config import PipelineConfig

STAGE_ORDER = (
    "revit",
    "eje",
    "tin",
    "secciones",
    "acabados",
    "calibracion",
    "pdf",
)

STAGE_DIRS = {
    "revit": "01_revit",
    "eje": "02_eje",
    "tin": "03_tin",
    "secciones": "04_secciones",
    "acabados": "05_acabados",
    "calibracion": "06_calibracion",
    "pdf": "07_pdf",
}

STAGE_LABELS = {
    "revit": ("Exportación", "3D completo, carretera y topo"),
    "eje": ("Eje", "Principal + intersecciones"),
    "tin": ("Superficies", "TIN de carretera y topografía"),
    "secciones": ("Secciones", "Civil 3D"),
    "acabados": ("Acabados", "Corte de todo el 3D por estación"),
    "calibracion": ("Calibración", "Contra las secciones trazadas"),
    "pdf": ("PDF", "Láminas A3 1:75 y PDF único"),
}


@dataclass
class StageSpec:
    """Una etapa y sus archivos de entrada/salida."""

    id: str
    directory: Path
    inputs: list[Path] = field(default_factory=list)
    outputs: list[Path] = field(default_factory=list)

    @property
    def out(self) -> Path:
        return self.directory / "out"

    @property
    def status(self) -> Path:
        return self.out / "status.json"


def stage_dir(config: PipelineConfig, stage: str) -> Path:
    """Return the results directory of a stage for this pipeline."""
    if stage not in STAGE_DIRS:
        raise KeyError(f"etapa desconocida: {stage}")
    root = Path(config.project.root)
    return root / "stages" / STAGE_DIRS[stage]


def stage_spec(config: PipelineConfig, stage: str) -> StageSpec:
    """Return the stage and the files of the previous stage it consumes."""
    directory = stage_dir(config, stage)
    inputs: list[Path] = []
    for candidate in (
        "01_revit/out/3D_All.dwg",
        "02_eje/out/axis_probe.json",
        "03_tin/out/Civil3D_TIN.dwg",
        "05_acabados/out/sections_all.dxf",
    ):
        path = Path(config.project.root) / "stages" / candidate
        if path.is_file():
            inputs.append(path)
    return StageSpec(stage, directory, inputs=inputs)


def read_status(config: PipelineConfig, stage: str) -> dict[str, Any]:
    """Read the status written by the last run of a stage."""
    path = stage_dir(config, stage) / "out" / "status.json"
    if not path.is_file():
        return {"stage": stage, "state": "pendiente"}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return {"stage": stage, "state": "error", "error": str(path)}
    data.setdefault("stage", stage)
    data.setdefault("state", "ok" if data.get("ok") else "error")
    return data


def write_status(
    config: PipelineConfig,
    stage: str,
    ok: bool,
    message: str = "",
    metrics: dict[str, Any] | None = None,
) -> Path:
    """Write the status of a stage after it finishes."""
    directory = stage_dir(config, stage)
    directory.mkdir(parents=True, exist_ok=True)
    payload = {
        "stage": stage,
        "ok": bool(ok),
        "state": "ok" if ok else "error",
        "message": message,
        "finished": datetime.now(timezone.utc).isoformat(),
        "metrics": metrics or {},
    }
    path = directory / "out" / "status.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return path
