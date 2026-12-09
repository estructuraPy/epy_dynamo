"""The Studio-facing contract."""

from __future__ import annotations

import pytest

from epy_dynamo.epy_suite_connect import (
    StudioConnectError,
    StudioManifest,
    available,
    command,
    handoff,
    launch_hint,
    manifest,
    register,
    unregister,
)


def test_manifest_matches_the_catalog_entry():
    entry = manifest()
    assert entry.app_id == "epy_dynamo"
    assert entry.component == "dynamo"
    assert entry.register == "none"
    assert entry.registers is False
    assert entry.claims_default is False
    assert entry.as_dict()["id"] == "epy_dynamo"


def test_registration_says_it_claims_nothing():
    lines = register([])
    assert len(lines) == 1
    assert "claims no document type" in lines[0]
    assert unregister()[0].startswith("epy_dynamo:")


def test_launch_hint_names_the_entry_point():
    hint = launch_hint()
    assert hint == {
        "app_id": "epy_dynamo",
        "entry_point": "epy_dynamo.app",
    }


def test_handoff_reads_the_payload():
    request = handoff({"path": "x.epyson", "stage": "tin"})
    assert request.path == "x.epyson"
    assert request.stage == "tin"
    with pytest.raises(StudioConnectError):
        handoff({})


def test_command_and_availability():
    assert command()[0] == "epy_dynamo"
    assert available() is True


def test_bad_register_mode_is_refused():
    with pytest.raises(ValueError):
        StudioManifest("x", "X", "d", "c", "magic")
    with pytest.raises(ValueError):
        StudioManifest("x", "X", "d", "c", "none", ("epyson",))
