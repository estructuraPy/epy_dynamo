"""The Studio connection: launch hint, hand-off and command."""

from __future__ import annotations

import pytest

from epy_dynamo.epy_suite_connect import (
    StudioConnectError,
    _studio_hooks,
    available,
    command,
    handoff,
    launch_hint,
)
from epy_dynamo.epy_suite_connect._studio_hooks._connect import open_app


def test_launch_hint_names_the_entry_point():
    hint = launch_hint()
    assert hint == {
        "app_id": "epy_dynamo",
        "entry_point": "epy_dynamo.dynamo",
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


def test_no_implicit_handoff_is_opened():
    assert open_app() is None
    assert _studio_hooks is not None
