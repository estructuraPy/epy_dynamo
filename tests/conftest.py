"""Shared fixtures: headless Qt and a disposable pipeline workspace."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("EPY_DYNAMO_LANGUAGE", "es")

import pytest  # noqa: E402

from epy_dynamo._core._config import default_pipeline  # noqa: E402


@pytest.fixture
def workspace(tmp_path):
    """Return a configuration whose workspace is fully staged."""
    root = tmp_path / "pipeline"
    folders = [
        "stages/00_shared/config",
        "stages/00_shared/scripts",
        "stages/00_shared/tools/GeometryProbe/bin/Release",
        "stages/01_revit/graphs/01_revit_export",
        "stages/01_revit/runners/revit/bin",
        "stages/02_eje/scripts",
        "stages/03_tin/graphs/02_civil3d_tin",
        "stages/03_tin/runners/civil3d/bin",
        "stages/00_runs/out",
        "stages/00_runs/logs",
    ]
    for folder in folders:
        (root / folder).mkdir(parents=True, exist_ok=True)
    (root / "stages/00_shared/scripts/run_pipeline.ps1").write_text(
        "# orchestrator\n", encoding="utf-8"
    )
    (root / "stages/01_revit/graphs/01_revit_export/"
     "Revit_Export_DWG.dyn").write_text("{}", encoding="utf-8")
    (root / "stages/03_tin/graphs/02_civil3d_tin/"
     "Civil3D_Build_TIN.dyn").write_text("{}", encoding="utf-8")
    (root / "stages/01_revit/runners/revit/bin/"
     "RevitExportRunner.dll").write_text("", encoding="utf-8")
    (root / "stages/00_shared/tools/GeometryProbe/bin/Release/"
     "EpyGeometryProbe.dll").write_text("", encoding="utf-8")
    (root / "stages/02_eje/scripts/derive_axis.py").write_text(
        "# axis\n", encoding="utf-8"
    )
    (root / "stages/03_tin/runners/civil3d/bin/"
     "Civil3DTinRunner.dll").write_text("", encoding="utf-8")
    model = tmp_path / "modelo.rvt"
    model.write_text("rvt", encoding="utf-8")
    revit = tmp_path / "Revit.exe"
    revit.write_text("", encoding="utf-8")
    civil = tmp_path / "acad.exe"
    civil.write_text("", encoding="utf-8")
    config = default_pipeline()
    config.project.root = str(root)
    config.project.source = str(tmp_path)
    config.project.model = model.name
    config.revit.exe = str(revit)
    config.civil3d.exe = str(civil)
    config.path = root / "stages/00_shared/config/pipeline.epyson"
    config.save()
    return config
