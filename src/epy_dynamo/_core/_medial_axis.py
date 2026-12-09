"""Derive a vehicular axis from the paved footprint.

The Revit model has no explicit centre line: the vehicular passage is a
paved region (the ``Adoquín A1`` floor). The axis is therefore derived
from the footprint polygon:

* ``medial_axis`` builds the Voronoi skeleton of the boundary and keeps
  its longest path -- the correct answer for a corridor, including one
  that bends.
* ``slices`` cuts the footprint along its principal direction and joins
  the median of each slice; it is the reliable fallback.
* ``pca`` is the straight principal line, for a plain rectangular site.
* ``manual`` uses the points the user typed in the document.

Every result is a polyline in model units, with its method, length,
aspect ratio and any warning stated so the GUI can show them.
"""

from __future__ import annotations

import heapq
import math
from dataclasses import dataclass, field

import numpy as np

__all__ = [
    "AxisResult",
    "derive_axis",
    "demo_polygon",
    "polygon_area",
    "polyline_length",
]


@dataclass(frozen=True)
class AxisResult:
    """The derived axis and the evidence behind it.

    Attributes:
        points: The polyline, in model units.
        method: The method that produced it.
        length: Its 2D length.
        aspect: Major-to-minor span ratio of the footprint.
        warnings: Anything that degrades confidence.
    """

    points: tuple[tuple[float, float], ...]
    method: str
    length: float
    aspect: float
    warnings: tuple[str, ...] = field(default=())

    def as_list(self) -> list[list[float]]:
        """Return the polyline as JSON-ready coordinates."""
        return [[float(x), float(y)] for x, y in self.points]


def polygon_area(polygon: list[tuple[float, float]]) -> float:
    """Return the unsigned area of a 2D polygon."""
    points = np.asarray(polygon, dtype=float)
    if len(points) < 3:
        return 0.0
    x, y = points[:, 0], points[:, 1]
    area = np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))
    return float(abs(area) / 2)


def polyline_length(points: list[tuple[float, float]]) -> float:
    """Return the 2D length of an open polyline."""
    if len(points) < 2:
        return 0.0
    array = np.asarray(points, dtype=float)
    return float(np.sum(np.linalg.norm(np.diff(array, axis=0), axis=1)))


def _as_array(polygon: list[tuple[float, float]]) -> np.ndarray:
    points = np.asarray(polygon, dtype=float)
    if points.ndim != 2 or points.shape[1] != 2 or len(points) < 3:
        raise ValueError("el polígono necesita al menos tres puntos 2D")
    return points


def _inside(points: np.ndarray, polygon: np.ndarray) -> np.ndarray:
    """Vectorised ray casting for every point against one polygon."""
    if len(points) == 0:
        return np.zeros(0, dtype=bool)
    x = points[:, 0]
    y = points[:, 1]
    inside = np.zeros(len(points), dtype=bool)
    px = polygon[:, 0]
    py = polygon[:, 1]
    j = len(px) - 1
    for i in range(len(px)):
        yi, yj = py[i], py[j]
        xi, xj = px[i], px[j]
        crosses = (yi > y) != (yj > y)
        with np.errstate(divide="ignore", invalid="ignore"):
            x_cross = (xj - xi) * (y - yi) / (yj - yi) + xi
        inside ^= crosses & (x < x_cross)
        j = i
    return inside


def _boundary_samples(polygon: np.ndarray, spacing: float) -> np.ndarray:
    samples: list[tuple[float, float]] = []
    count = len(polygon)
    for index in range(count):
        start = polygon[index]
        end = polygon[(index + 1) % count]
        length = float(np.linalg.norm(end - start))
        steps = max(1, int(math.ceil(length / max(spacing, 1e-6))))
        for step in range(steps):
            t = step / steps
            samples.append(
                (
                    float(start[0] + (end[0] - start[0]) * t),
                    float(start[1] + (end[1] - start[1]) * t),
                )
            )
    return np.asarray(samples, dtype=float)


def _raster_points(
    polygon: np.ndarray, resolution: float | None = None
) -> np.ndarray:
    min_x, min_y = polygon.min(axis=0)
    max_x, max_y = polygon.max(axis=0)
    width = max(max_x - min_x, 1e-6)
    height = max(max_y - min_y, 1e-6)
    if resolution is None or resolution <= 0:
        resolution = max(width, height) / 220.0
    nx = max(8, min(420, int(math.ceil(width / resolution))))
    ny = max(8, min(420, int(math.ceil(height / resolution))))
    xs = min_x + (np.arange(nx) + 0.5) * width / nx
    ys = min_y + (np.arange(ny) + 0.5) * height / ny
    grid_x, grid_y = np.meshgrid(xs, ys)
    points = np.column_stack((grid_x.ravel(), grid_y.ravel()))
    return points[_inside(points, polygon)]


def _principal(
    points: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, float, np.ndarray]:
    centroid = points.mean(axis=0)
    centered = points - centroid
    covariance = np.cov(centered.T)
    values, vectors = np.linalg.eigh(covariance)
    order = np.argsort(values)
    minor = vectors[:, order[0]]
    major = vectors[:, order[-1]]
    u = centered @ major
    v = centered @ minor
    span_u = float(np.percentile(u, 99) - np.percentile(u, 1))
    span_v = float(np.percentile(v, 99) - np.percentile(v, 1))
    aspect = span_u / max(span_v, 1e-9)
    return major, minor, aspect, centroid


def _smooth(points: np.ndarray, window: int) -> np.ndarray:
    if window <= 1 or len(points) < 3:
        return points
    size = min(int(window), len(points) - 1)
    if size <= 1:
        return points
    kernel = np.ones(size) / size
    padded = np.vstack((points[0], points, points[-1]))
    smoothed = np.column_stack(
        (
            np.convolve(padded[:, 0], kernel, mode="valid"),
            np.convolve(padded[:, 1], kernel, mode="valid"),
        )
    )
    smoothed[0] = points[0]
    smoothed[-1] = points[-1]
    return smoothed


def _rdp(points: np.ndarray, epsilon: float) -> np.ndarray:
    if len(points) < 3 or epsilon <= 0:
        return points
    start, end = points[0], points[-1]
    line = end - start
    norm = float(np.linalg.norm(line))
    if norm < 1e-12:
        distances = np.linalg.norm(points - start, axis=1)
    else:
        relative = points - start
        cross = line[0] * relative[:, 1] - line[1] * relative[:, 0]
        distances = np.abs(cross) / norm
    index = int(np.argmax(distances))
    if float(distances[index]) > epsilon:
        left = _rdp(points[: index + 1], epsilon)
        right = _rdp(points[index:], epsilon)
        return np.vstack((left[:-1], right))
    return np.vstack((start, end))


def _slice_axis(
    polygon: np.ndarray, bins: int = 80
) -> tuple[np.ndarray, float]:
    points = _raster_points(polygon)
    if len(points) < 12:
        raise ValueError("la huella es demasiado pequeña para muestrear")
    major, minor, aspect, centroid = _principal(points)
    centered = points - centroid
    u = centered @ major
    v = centered @ minor
    count = max(8, min(bins, len(points) // 4))
    edges = np.linspace(float(u.min()), float(u.max()), count + 1)
    centers: list[float] = []
    medians: list[float] = []
    for index in range(count):
        if index < count - 1:
            upper = u < edges[index + 1]
        else:
            upper = u <= edges[index + 1]
        mask = (u >= edges[index]) & upper
        if int(mask.sum()) < 3:
            continue
        centers.append(float((edges[index] + edges[index + 1]) / 2))
        medians.append(float(np.median(v[mask])))
    if len(centers) < 2:
        raise ValueError("no se pudieron formar cortes transversales")
    axis = (
        centroid
        + np.outer(np.asarray(centers), major)
        + np.outer(np.asarray(medians), minor)
    )
    return axis, aspect


def _dijkstra(
    adjacency: dict[int, list[tuple[int, float]]], source: int
) -> tuple[dict[int, float], dict[int, int]]:
    distance = {source: 0.0}
    previous: dict[int, int] = {}
    queue: list[tuple[float, int]] = [(0.0, source)]
    while queue:
        current, node = heapq.heappop(queue)
        if current > distance.get(node, math.inf):
            continue
        for neighbour, weight in adjacency.get(node, []):
            candidate = current + weight
            if candidate < distance.get(neighbour, math.inf):
                distance[neighbour] = candidate
                previous[neighbour] = node
                heapq.heappush(queue, (candidate, neighbour))
    return distance, previous


def _longest_path(
    adjacency: dict[int, list[tuple[int, float]]],
) -> list[int]:
    if not adjacency:
        return []
    start = next(iter(adjacency))
    distances, _ = _dijkstra(adjacency, start)
    far = max(distances, key=distances.get)
    distances, previous = _dijkstra(adjacency, far)
    end = max(distances, key=distances.get)
    path = [end]
    while path[-1] in previous:
        path.append(previous[path[-1]])
    path.reverse()
    return path


def _voronoi_axis(
    polygon: np.ndarray, resolution: float | None = None
) -> tuple[np.ndarray, float]:
    try:
        from scipy.spatial import Voronoi
    except ImportError as exc:  # pragma: no cover - scipy is a dependency
        raise ValueError("scipy no está disponible") from exc
    bounds = polygon.max(axis=0) - polygon.min(axis=0)
    spacing = (
        resolution
        if resolution
        else max(float(np.linalg.norm(bounds)) / 160.0, 0.15)
    )
    samples = _boundary_samples(polygon, spacing)
    if len(samples) < 8:
        raise ValueError("la huella no tiene suficientes puntos de borde")
    voronoi = Voronoi(samples)
    vertices = voronoi.vertices
    inside = _inside(vertices, polygon)
    adjacency: dict[int, list[tuple[int, float]]] = {}
    for first, second in voronoi.ridge_vertices:
        if first < 0 or second < 0:
            continue
        if not (inside[first] and inside[second]):
            continue
        weight = float(np.linalg.norm(vertices[first] - vertices[second]))
        if weight <= 1e-9:
            continue
        adjacency.setdefault(first, []).append((second, weight))
        adjacency.setdefault(second, []).append((first, weight))
    if not adjacency:
        raise ValueError("el esqueleto de Voronoi quedó vacío")
    path = _longest_path(adjacency)
    if len(path) < 2:
        raise ValueError("el esqueleto no tiene un camino utilizable")
    axis = vertices[np.asarray(path)]
    _, _, aspect, _ = _principal(_raster_points(polygon))
    return axis, aspect


def _pca_axis(polygon: np.ndarray) -> tuple[np.ndarray, float]:
    points = _raster_points(polygon)
    if len(points) < 12:
        points = polygon
    major, minor, aspect, centroid = _principal(points)
    centered = points - centroid
    u = centered @ major
    v = centered @ minor
    middle = float(np.median(v))
    first = centroid + float(np.percentile(u, 1)) * major + middle * minor
    last = centroid + float(np.percentile(u, 99)) * major + middle * minor
    return np.vstack((first, last)), aspect


def _finish(
    axis: np.ndarray,
    aspect: float,
    method: str,
    smooth: int,
    simplify: float,
    warnings: list[str],
) -> AxisResult:
    if len(axis) < 2:
        raise ValueError("el eje calculado no tiene dos puntos")
    smoothed = _smooth(np.asarray(axis, dtype=float), smooth)
    reduced = _rdp(smoothed, float(simplify))
    ordered = tuple((float(point[0]), float(point[1])) for point in reduced)
    return AxisResult(
        points=ordered,
        method=method,
        length=polyline_length(list(ordered)),
        aspect=float(aspect),
        warnings=tuple(warnings),
    )


def derive_axis(
    polygon: list[tuple[float, float]],
    *,
    method: str = "medial_axis",
    smooth: int = 3,
    simplify: float = 0.05,
    min_aspect: float = 1.4,
    manual_points: list[list[float]] | None = None,
) -> AxisResult:
    """Derive the vehicular axis from a footprint polygon.

    Args:
        polygon: The outer boundary, in model units.
        method: ``medial_axis``, ``slices``, ``pca`` or ``manual``.
        smooth: Moving-average window; 1 disables it.
        simplify: Ramer-Douglas-Peucker tolerance, in model units.
        min_aspect: Below this major-to-minor ratio the axis is
            reported as ambiguous.
        manual_points: The polyline for the ``manual`` method.

    Returns:
        The axis, its method, length, aspect and warnings.

    Raises:
        ValueError: When the polygon is unusable or no method produces
            a polyline.
    """
    outer = _as_array(polygon)
    warnings: list[str] = []
    if method == "manual":
        if not manual_points or len(manual_points) < 2:
            raise ValueError("el eje manual necesita al menos dos puntos")
        axis = np.asarray(manual_points, dtype=float)
        _, _, aspect, _ = _principal(_raster_points(outer))
        return _finish(axis, aspect, "manual", smooth, simplify, warnings)
    if method not in {"medial_axis", "slices", "pca"}:
        raise ValueError(f"método de eje desconocido: {method}")
    if method == "medial_axis":
        try:
            axis, aspect = _voronoi_axis(outer)
        except (ValueError, IndexError):
            axis, aspect = _slice_axis(outer)
            warnings.append(
                "el esqueleto de Voronoi no fue utilizable; se usaron cortes"
            )
    elif method == "slices":
        axis, aspect = _slice_axis(outer)
    else:
        axis, aspect = _pca_axis(outer)
    if aspect < min_aspect:
        warnings.append(
            f"la huella es poco alargada (aspecto {aspect:.2f} < "
            f"{min_aspect:.2f}); el eje puede ser ambiguo"
        )
    return _finish(axis, aspect, method, smooth, simplify, warnings)


def _corridor_polygon(
    centerline: list[tuple[float, float]], half_width: float
) -> list[tuple[float, float]]:
    points = np.asarray(centerline, dtype=float)
    tangents = np.gradient(points, axis=0)
    lengths = np.linalg.norm(tangents, axis=1)
    lengths[lengths == 0] = 1.0
    tangents = tangents / lengths[:, None]
    normals = np.column_stack((-tangents[:, 1], tangents[:, 0]))
    left = points + normals * half_width
    right = points - normals * half_width
    return [tuple(point) for point in np.vstack((left, right[::-1]))]


def demo_polygon() -> list[tuple[float, float]]:
    """Return a curved promenade footprint for the preview and tests."""
    samples = np.linspace(0.0, 1.0, 41)
    centerline = [
        (float(130.0 * t), float(9.0 * math.sin(2.0 * math.pi * t)))
        for t in samples
    ]
    return _corridor_polygon(centerline, 6.0)
