"""epy_dynamo - Revit 2026 to Civil 3D 2027 automation for the ePy suite.

The application is a control panel over one pipeline workspace: a
``pipeline.epyson`` document names the Revit model, the export setup, the
views, the Civil 3D surfaces and the sampling that produces sections.

The geometry helpers and the configuration model are importable without
Qt, so tests and the Dynamo Python nodes can share them::

    from epy_dynamo import PipelineConfig, derive_axis

The GUI entry point is ``epy_dynamo.app:main``.
"""

from __future__ import annotations

from epy_export import pin_system_icu

from epy_dynamo._core._config import (
    CivilConfig,
    PipelineConfig,
    ProjectConfig,
    RevitConfig,
    RevitView,
    default_pipeline,
    open_config,
)
from epy_dynamo._core._medial_axis import AxisResult, derive_axis

__version__ = "0.1.0"
__author__ = "Ing. Angel Navarro-Mora M.Sc."

__all__ = [
    "AxisResult",
    "CivilConfig",
    "PipelineConfig",
    "ProjectConfig",
    "RevitConfig",
    "RevitView",
    "default_pipeline",
    "derive_axis",
    "open_config",
    "__version__",
]

pin_system_icu()
