"""``epy_dynamo.dynamo``: the public module wraps the application entry."""

from __future__ import annotations

from epy_dynamo import dynamo
from epy_dynamo._ui import _app


def test_the_public_main_runs_the_application(monkeypatch) -> None:
    seen: list[list[str] | None] = []

    def fake(argv: list[str] | None = None) -> int:
        seen.append(argv)
        return 7

    monkeypatch.setattr(_app, "main", fake)
    assert dynamo.__all__ == ["main"]
    assert dynamo.main(["--version"]) == 7
    assert seen == [["--version"]]
