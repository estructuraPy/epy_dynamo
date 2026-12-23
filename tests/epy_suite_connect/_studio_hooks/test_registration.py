"""The Studio registration."""

from __future__ import annotations

from dataclasses import replace

from epy_dynamo.epy_suite_connect import manifest, register, unregister
from epy_dynamo.epy_suite_connect._studio_hooks import _registration


def test_registration_says_it_claims_nothing():
    lines = register([])
    assert len(lines) == 1
    assert "claims no document type" in lines[0]
    assert unregister()[0].startswith("epy_dynamo:")


def test_a_registering_application_lists_its_document_types(monkeypatch):
    entry = replace(manifest(), register="default", document_types=("epyson",))
    monkeypatch.setattr(_registration, "manifest", lambda: entry)
    lines = _registration.register(["--as-default"])
    assert "as default" in lines[0] and lines[1].strip().startswith(".epyson")
    assert "as openwith" in _registration.register([])[0]
    assert "registration removed" in _registration.unregister()[0]
