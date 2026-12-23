"""The bundled ``.epyson`` entries, read through the one store."""

from __future__ import annotations

import pytest
from epy_kepygit.epy_suite_connect import ConfigEntryError

import epy_dynamo
from epy_dynamo import epy_suite_connect
from epy_dynamo._core import _loaders
from epy_dynamo._core._loaders import (
    STORE,
    clear_config_caches,
    config_catalogue,
    read_config,
    remove_config,
    settings,
    template,
    write_config,
)

# kepygit derives the id key from the folder; "media" is a plural already.
_IRREGULAR = {"media": "medium"}
_SHIPPED = [
    (category, entry_id)
    for category, ids in config_catalogue().items()
    for entry_id in ids
]


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv(STORE.home_env, str(tmp_path))
    yield tmp_path
    clear_config_caches()


@pytest.mark.parametrize(("category", "entry_id"), _SHIPPED)
def test_every_shipped_entry_loads_under_its_own_id(home, category, entry_id):
    data = read_config(category, entry_id)
    stem = category.strip("_").removesuffix("s")
    key = f"{_IRREGULAR.get(stem, stem)}_id"
    assert next(iter(data)) == key
    assert data[key] == entry_id


def test_the_categories_are_discovered():
    assert config_catalogue() == {
        "_catalogs": ["pipeline"],
        "_media": ["application_icons"],
        "_settings": ["settings"],
    }


def test_settings_has_the_standard_header(home):
    data = settings()
    assert data["setting_id"] == "settings"
    assert data["language"] == "es"


def test_template_is_a_pipeline_document(home):
    data = template()
    assert data["catalog_id"] == "pipeline"
    assert data["revit"]["export_setup"] == "Export_Civil_Polymesh"
    assert "axis" not in data


def test_an_added_entry_is_listed_and_loads(home):
    write_config("_settings", "extra", {"setting_id": "extra", "v": 1})
    assert "extra" in _loaders.list_config("_settings")
    assert read_config("_settings", "extra")["v"] == 1


def test_a_removed_entry_breaks_only_itself(home):
    remove_config("_settings", "settings")
    with pytest.raises(ConfigEntryError, match="settings"):
        settings()
    assert template()["catalog_id"] == "pipeline"


def test_an_absent_entry_is_refused_by_name(home):
    with pytest.raises(ConfigEntryError, match="ghost"):
        read_config("_settings", "ghost")


@pytest.mark.parametrize("name", _loaders.__all__)
def test_the_door_and_the_package_expose_the_same_names(name):
    if name in ("STORE", "settings", "template"):
        return
    assert getattr(epy_suite_connect, name) is getattr(_loaders, name)
    assert getattr(epy_dynamo, name) is getattr(_loaders, name)
