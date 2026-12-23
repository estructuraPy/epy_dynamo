"""Registration and launch hint, stated by the application itself."""

from __future__ import annotations

from typing import Any

from epy_dynamo.epy_suite_connect._studio_hooks._manifest import manifest

__all__ = ["launch_hint", "register", "unregister"]


def register(argv: list[str] | None = None) -> list[str]:
    """Register this application's document types, or say it claims none."""
    entry = manifest()
    if not entry.registers:
        return [
            f"{entry.app_id}: claims no document type; nothing to register."
        ]
    as_default = "--as-default" in list(argv or [])
    mode = "default" if as_default and entry.claims_default else "openwith"
    lines = [
        f"{entry.app_id}: registers {','.join(entry.document_types)} "
        f"as {mode}."
    ]
    lines.extend(f"  .{ext} -> {entry.app_id}" for ext in entry.document_types)
    return lines


def unregister() -> list[str]:
    """Remove this application's registration, or say there is none."""
    entry = manifest()
    if not entry.registers:
        return [
            f"{entry.app_id}: claims no document type; nothing was "
            f"registered to remove."
        ]
    return [
        f"{entry.app_id}: registration removed for "
        f"{','.join(entry.document_types)}."
    ]


def launch_hint() -> dict[str, Any]:
    """Return the launch hint this application wants Studio to pass."""
    entry = manifest()
    return {
        "app_id": entry.app_id,
        "entry_point": entry.entry_point,
    }
