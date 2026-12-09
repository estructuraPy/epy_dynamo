"""The bundled catalogs."""

from __future__ import annotations

import json

import pytest

from epy_dynamo._config._loader import read_epyson, settings, template


def test_settings_has_the_standard_header():
    data = settings()
    assert data["config_id"] == "settings"
    assert data["language"] == "es"
    assert "medial_axis" in data["axis_methods"]


def test_template_is_a_pipeline_document():
    data = template()
    assert data["config_id"] == "pipeline"
    assert data["revit"]["export_setup"] == "Export_Civil_Polymesh"
    assert data["axis"]["material"] == "Adoquín A1"


def test_missing_catalog(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "epy_dynamo._config._loader.config_dir",
        lambda: tmp_path,
    )
    with pytest.raises(FileNotFoundError):
        read_epyson("nope")


def test_wrong_config_id(tmp_path, monkeypatch):
    (tmp_path / "x.epyson").write_text(
        json.dumps(
            {
                "config_id": "otro",
                "version": "1",
                "description": "x",
                "audit_status": "n_a",
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        "epy_dynamo._config._loader.config_dir",
        lambda: tmp_path,
    )
    with pytest.raises(ValueError):
        read_epyson("x")
