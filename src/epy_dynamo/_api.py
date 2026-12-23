"""The single public door of epy_dynamo's application shell."""

from __future__ import annotations

__all__ = ["main"]


def main(argv: list[str] | None = None) -> int:
    """Run the application; ``argv`` defaults to the process arguments."""
    from epy_dynamo._ui._app import main as run

    return run(argv)
