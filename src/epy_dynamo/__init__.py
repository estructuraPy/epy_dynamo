"""epy_dynamo - Autodesk I/O bridge for the ePy suite.

Revit export and Civil 3D transport.

The application is a control panel over one pipeline workspace: a
``pipeline.epyson`` document names the Revit model, the export setup, the
views, the Civil 3D surfaces and the sampling that produces sections.

The configuration model is importable without Qt, so tests and the Dynamo
Python nodes can share it. Road geometry (alignments, sections, footprint
axes) lives in ``epy_highways``; this package only moves data between
Autodesk tools and the suite::

    from epy_dynamo import PipelineConfig

The GUI entry point is ``epy_dynamo.app:main``.
"""

from __future__ import annotations

from epy_export import pin_system_icu

from epy_dynamo._core._loaders import (
    ConfigEntryError,
    clear_config_caches,
    config_catalogue,
    config_categories,
    config_schema,
    list_config,
    read_config,
    remove_config,
    reset_config,
    set_config_value,
    user_config_home,
    write_config,
)
from epy_dynamo._core._schemas._config import (
    CivilConfig,
    PipelineConfig,
    ProjectConfig,
    RevitConfig,
    RevitView,
    default_pipeline,
    open_config,
)

__version__ = "0.1.0"
__author__ = "Ing. Angel Navarro-Mora M.Sc."

__all__ = [
    "ConfigEntryError",
    "clear_config_caches",
    "config_catalogue",
    "config_categories",
    "config_schema",
    "list_config",
    "read_config",
    "remove_config",
    "reset_config",
    "set_config_value",
    "user_config_home",
    "write_config",
    "CivilConfig",
    "PipelineConfig",
    "ProjectConfig",
    "RevitConfig",
    "RevitView",
    "default_pipeline",
    "open_config",
    "__version__",
]

pin_system_icu()
