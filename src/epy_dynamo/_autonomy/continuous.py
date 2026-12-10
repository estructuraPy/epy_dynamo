"""Continuous rodamiento top line.

The user rule (2026-12-10) fixes the calzada as the datum and requires one
continuous top surface for calzada, acera and vado.  Curb/bordillo steps
are leveled with a short ramp; jardinera bands are preserved and reported
separately.
"""

from __future__ import annotations

import numpy as np

JARDINERA = "JARDINERA"
STEP = 0.02
THRESHOLD = 0.05
TRANSITION = 0.60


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


def _inside(value: float, bands) -> bool:
    return any(lo <= value <= hi for lo, hi in bands)


def _jumps(grid: np.ndarray, values: np.ndarray, bands) -> list[float]:
    result: list[float] = []
    for index in range(1, len(grid)):
        if abs(values[index] - values[index - 1]) < THRESHOLD:
            continue
        middle = 0.5 * (grid[index] + grid[index - 1])
        if not _inside(middle, bands):
            result.append(middle)
    return result


def level_steps(offsets, elevations, bands=(), transition: float = TRANSITION,
                threshold: float = THRESHOLD, step: float = STEP,
                max_iterations: int = 40):
    """Level non-planter steps of a top line with short linear ramps."""
    x = np.asarray(offsets, float)
    z = np.asarray(elevations, float)
    if x.size < 3:
        return x, z
    grid = np.arange(float(x[0]), float(x[-1]) + step * 0.5, step)
    values = np.interp(grid, x, z)
    for _ in range(max_iterations):
        jumps = _jumps(grid, values, bands)
        if not jumps:
            break
        merged: list[list[float]] = []
        for middle in jumps:
            if merged and abs(middle - merged[-1][-1]) < transition * 0.75:
                merged[-1].append(middle)
            else:
                merged.append([middle])
        for group in merged:
            middle = sum(group) / len(group)
            lo = max(float(grid[0]), middle - transition / 2.0)
            hi = min(float(grid[-1]), middle + transition / 2.0)
            if hi - lo < 1e-6:
                continue
            z_lo = float(np.interp(lo, grid, values))
            z_hi = float(np.interp(hi, grid, values))
            mask = (grid >= lo) & (grid <= hi)
            values[mask] = np.interp(grid[mask], [lo, hi], [z_lo, z_hi])
    return grid, values


def level_assembly(offsets, elevations, section: dict):
    """Level one native assembly and preserve its jardinera bands."""
    bands = planter_bands(section)
    return level_steps(offsets, elevations, bands)
