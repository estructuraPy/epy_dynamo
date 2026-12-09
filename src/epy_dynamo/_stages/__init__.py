"""Etapas del pipeline dentro de la app.

El código de cada etapa vive aquí; ``pipeline/stages`` guarda únicamente
los resultados y cada etapa consume la salida de la anterior.
"""
from __future__ import annotations

from epy_dynamo._stages.base import (
    STAGE_DIRS,
    STAGE_LABELS,
    STAGE_ORDER,
    StageSpec,
    read_status,
    stage_dir,
    write_status,
)

__all__ = [
    "STAGE_DIRS",
    "STAGE_LABELS",
    "STAGE_ORDER",
    "StageSpec",
    "read_status",
    "stage_dir",
    "write_status",
]
