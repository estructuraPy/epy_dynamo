"""The pipeline document: defaults, round trip and validation."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from epy_dynamo._core._config import (
    ConfigError,
    PipelineConfig,
    default_pipeline,
    open_config,
)


def test_default_pipeline_names_the_model():
    config = default_pipeline()
    assert config.project.name == "paseo_de_los_estudiantes"
    assert config.project.model.endswith(".rvt")
    assert config.workspace_root.name == "pipeline"
    assert config.revit.views


def test_round_trip(tmp_path):
    config = default_pipeline()
    config.project.root = str(tmp_path)
    config.project.source = str(tmp_path)
    config.project.model = "modelo.rvt"
    (tmp_path / "modelo.rvt").write_text("x", encoding="utf-8")
    config.path = tmp_path / "config" / "pipeline.epyson"
    config.save()
    reopened = open_config(config.path)
    assert reopened.project.model == "modelo.rvt"
    assert reopened.to_document()["config_id"] == "pipeline"
    assert reopened.civil3d.sample_interval == 10.0


def test_model_path_respects_relative_and_absolute(tmp_path):
    config = default_pipeline()
    config.project.source = str(tmp_path)
    config.project.model = "a.rvt"
    assert config.model_path == tmp_path / "a.rvt"
    absolute = tmp_path / "b.rvt"
    config.project.model = str(absolute)
    assert config.model_path == absolute


def test_validation_stops_on_missing_model(tmp_path):
    config = default_pipeline()
    config.project.source = str(tmp_path)
    config.project.model = "missing.rvt"
    config.revit.exe = str(tmp_path / "Revit.exe")
    config.civil3d.exe = str(tmp_path / "acad.exe")
    report = config.validate()
    assert not report.ok
    assert any("modelo" in error for error in report.errors)


def test_validation_warns_about_missing_hosts(tmp_path):
    config = default_pipeline()
    config.project.source = str(tmp_path)
    config.project.model = "modelo.rvt"
    (tmp_path / "modelo.rvt").write_text("x", encoding="utf-8")
    config.revit.exe = str(tmp_path / "Revit.exe")
    config.civil3d.exe = str(tmp_path / "acad.exe")
    report = config.validate()
    assert report.ok
    assert any("Revit" in warning for warning in report.warnings)


def test_validation_rejects_manual_axis_without_points(tmp_path):
    config = default_pipeline()
    config.project.source = str(tmp_path)
    config.project.model = "modelo.rvt"
    (tmp_path / "modelo.rvt").write_text("x", encoding="utf-8")
    config.axis.method = "manual"
    report = config.validate()
    assert not report.ok


def test_validation_rejects_bad_sampling(tmp_path):
    config = default_pipeline()
    config.project.source = str(tmp_path)
    config.project.model = "modelo.rvt"
    (tmp_path / "modelo.rvt").write_text("x", encoding="utf-8")
    config.civil3d.sample_interval = 0
    config.civil3d.swath_left = 0
    report = config.validate()
    assert len([e for e in report.errors if "positiv" in e]) >= 2


def test_open_config_reports_bad_json(tmp_path):
    target = tmp_path / "pipeline.epyson"
    target.write_text("{", encoding="utf-8")
    with pytest.raises(ConfigError):
        open_config(target)


def test_open_config_requires_the_pipeline_id(tmp_path):
    target = tmp_path / "pipeline.epyson"
    target.write_text(json.dumps({"config_id": "otro"}), encoding="utf-8")
    with pytest.raises(ConfigError):
        open_config(target)


def test_open_config_rejects_arrays(tmp_path):
    target = tmp_path / "pipeline.epyson"
    target.write_text("[]", encoding="utf-8")
    with pytest.raises(ConfigError):
        open_config(target)


def test_from_document_rejects_unknown_id():
    with pytest.raises(ConfigError):
        PipelineConfig.from_document({"config_id": "x"})


def test_save_creates_the_folder(tmp_path):
    config = default_pipeline()
    config.project.root = str(tmp_path)
    target = tmp_path / "nested" / "pipeline.epyson"
    path = config.save(target)
    assert path == target
    assert path.is_file()
    assert Path(config.path) == target



