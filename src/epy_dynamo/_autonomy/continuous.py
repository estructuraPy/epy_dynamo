"""Jardinera bands of one section.

The top line is the cornered envelope of the section: acera, bordillo,
vado and calzada meet at real vertices and are NOT leveled.  This module
only locates the jardinera bands so the metric can label them separately.
"""

from __future__ import annotations

JARDINERA = "JARDINERA"


def planter_bands(section: dict, half_width: float = 1.5) -> list[tuple[float, float]]:
    """Return the x bands of the jardinera annotations of one section."""
    values: list[float] = []
    for ann in section.get("annotations") or []:
        if ann.get("kind") not in ("text", "mtext"):
            continue
        if JARDINERA not in str(ann.get("text", "")).upper():
            continue
        position = ann.get("position") or []
        if position:
            try:
                values.append(float(position[0]))
            except (TypeError, ValueError):
                continue
    return [(value - half_width, value + half_width) for value in values]
