"""The small translation surface."""

from __future__ import annotations

import pytest

from epy_dynamo._core._utils import _i18n as i18n


@pytest.fixture(autouse=True)
def _restore_language():
    original = i18n.current_language()
    yield
    i18n.set_language(original)


def test_spanish_is_the_default():
    assert i18n.current_language() == "es"
    assert i18n.tr("app") == "ePy Dynamo"
    assert i18n.tr("Save") == "Guardar"


def test_switch_to_english_and_back():
    i18n.set_language("en")
    assert i18n.tr("Save") == "Save"
    i18n.set_language("es")
    assert i18n.tr("Save") == "Guardar"


def test_unknown_language_is_ignored():
    before = i18n.current_language()
    i18n.set_language("fr")
    assert i18n.current_language() == before


def test_callbacks_run_on_change():
    calls: list[str] = []
    i18n.on_language_changed(lambda: calls.append(i18n.current_language()))
    i18n.set_language("en")
    assert calls[-1] == "en"


def test_formatting():
    assert "{n}" not in i18n.tr("Could not save: {error}", error="x")
