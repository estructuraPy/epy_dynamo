"""Module entry point."""

from __future__ import annotations

import runpy

import pytest


def test_the_module_entry_point_exits_with_the_application_status(monkeypatch):
    import epy_dynamo.app

    monkeypatch.setattr(epy_dynamo.app, "main", lambda *a, **k: 7)
    with pytest.raises(SystemExit) as raised:
        runpy.run_module("epy_dynamo", run_name="__main__")
    assert raised.value.code == 7


def test_importing_the_module_does_not_start_the_application(monkeypatch):
    import epy_dynamo.app

    called = []
    monkeypatch.setattr(
        epy_dynamo.app, "main", lambda *a, **k: called.append(1)
    )
    runpy.run_module("epy_dynamo.__main__", run_name="epy_dynamo_not_main")
    assert called == []
