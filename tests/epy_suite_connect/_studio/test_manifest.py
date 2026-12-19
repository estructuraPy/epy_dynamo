"""The Studio manifest."""

from __future__ import annotations

import pytest

from epy_dynamo.epy_suite_connect import StudioManifest, manifest


def test_manifest_matches_the_catalog_entry():
    entry = manifest()
    assert entry.app_id == "epy_dynamo"
    assert entry.component == "dynamo"
    assert entry.register == "none"
    assert entry.registers is False
    assert entry.claims_default is False
    assert entry.as_dict()["id"] == "epy_dynamo"


def test_bad_register_mode_is_refused():
    with pytest.raises(ValueError):
        StudioManifest("x", "X", "d", "c", "magic")
    with pytest.raises(ValueError):
        StudioManifest("x", "X", "d", "c", "none", ("epyson",))
