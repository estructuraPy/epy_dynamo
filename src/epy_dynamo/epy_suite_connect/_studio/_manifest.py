"""One application's Studio identity, stated from the application side.

The values here are the ones ``epy_studio``'s ``apps.epyson`` carries for
this application: the same ``id``, the same ``display``, the same
``register`` mode. The duplication is deliberate: a build can assert the
two agree instead of letting them drift.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

__all__ = ["MANIFEST", "StudioManifest", "manifest"]

_REGISTER_MODES = frozenset({"default", "openwith", "none"})


@dataclass(frozen=True)
class StudioManifest:
    """What Studio needs to know about one application."""

    app_id: str
    display: str
    description: str
    component: str
    register: str
    document_types: tuple[str, ...] = ()
    icon: str = ""
    entry_point: str = ""

    def __post_init__(self) -> None:
        """Refuse a register mode nobody handles, or an implied claim."""
        if self.register not in _REGISTER_MODES:
            raise ValueError(
                f"{self.app_id}: register is {self.register!r}, which is "
                f"none of {sorted(_REGISTER_MODES)}."
            )
        if self.register == "none" and self.document_types:
            raise ValueError(
                f"{self.app_id}: register is 'none' but document_types "
                f"is not empty."
            )

    @property
    def claims_default(self) -> bool:
        """Whether this application may register as the default handler."""
        return self.register == "default"

    @property
    def registers(self) -> bool:
        """Whether this application registers any document type at all."""
        return self.register != "none"

    def as_dict(self) -> dict[str, Any]:
        """Return the JSON-ready mapping Studio would read."""
        return {
            "id": self.app_id,
            "display": self.display,
            "description": self.description,
            "component": self.component,
            "register": self.register,
            "document_types": list(self.document_types),
            "icon": self.icon,
            "entry_point": self.entry_point,
        }


MANIFEST = StudioManifest(
    app_id="epy_dynamo",
    display="ePy Dynamo",
    description=(
        "Revit 2026 to Civil 3D 2027 - DWG views, TIN surfaces, axis "
        "and sections"
    ),
    component="dynamo",
    register="none",
    document_types=(),
    icon="",
    entry_point="epy_dynamo.app",
)
"""ePy Dynamo's identity as ePy Studio's selector sees it."""


def manifest() -> StudioManifest:
    """Return this application's Studio manifest."""
    return MANIFEST
