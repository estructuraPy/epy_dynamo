"""Etapa del eje: dibujo en planta y perfil longitudinal."""
from __future__ import annotations

import json
import math
from pathlib import Path

import ezdxf
import numpy as np

from epy_dynamo._core._config import PipelineConfig
from epy_dynamo._stages.base import stage_dir, write_status
from epy_dynamo._stages.calibracion import _axis_at, _main_chain, _profiles

LAYER_AXIS = "EPY-EJE"
LAYER_BRANCH = "EPY-EJE-RAMAL"
LAYER_ROAD = "EPY-CARRETERA"
LAYER_STATION = "EPY-ESTACION"
LAYER_TEXT = "EPY-TEXTO"


def _read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _road(probe: dict):
    for name, data in probe.get("layers", {}).items():
        if name.upper().startswith("C-ROAD"):
            return data.get("vertices") or [], data.get("triangles") or []
    return [], []


def _setup(doc):
    doc.header["$INSUNITS"] = 6
    doc.layers.add(LAYER_AXIS, color=4)
    doc.layers.add(LAYER_BRANCH, color=3)
    doc.layers.add(LAYER_ROAD, color=8)
    doc.layers.add(LAYER_STATION, color=2)
    doc.layers.add(LAYER_TEXT, color=7)


def build_plan(config: PipelineConfig) -> dict:
    """Dibuja el eje principal y los ramales en planta sobre la carretera."""
    root = Path(config.project.root)
    axis = _read(root / "stages" / "02_eje" / "out" / "axis_probe.json")
    probe = _read(root / "stages" / "05_acabados" / "out" / "probe_all.json")
    chains = _main_chain(axis.get("lines", []))
    if not chains:
        write_status(config, "eje", False, "no se encontro el eje")
        return {"ok": False, "error": "sin eje"}
    main, branches = chains[0], chains[1:]
    vertices, triangles = _road(probe)
    doc = ezdxf.new("R2010")
    _setup(doc)
    msp = doc.modelspace()
    for triangle in triangles:
        try:
            points = [vertices[int(index)] for index in triangle]
        except (IndexError, ValueError):
            continue
        if len(points) != 3:
            continue
        for index in range(3):
            a, b = points[index], points[(index + 1) % 3]
            msp.add_line((a[0], a[1]), (b[0], b[1]),
                         dxfattribs={"layer": LAYER_ROAD})
    for chain in [main] + branches:
        layer = LAYER_AXIS if chain is main else LAYER_BRANCH
        points = [(point[0], point[1]) for point in chain["points"]]
        msp.add_lwpolyline(points, dxfattribs={"layer": layer})
        for station in np.arange(0.0, chain["length"] + 1e-9, 20.0):
            point, tangent = _axis_at(chain["points"], float(station))
            normal = (-tangent[1], tangent[0])
            msp.add_line(
                (point[0] - normal[0] * 0.8, point[1] - normal[1] * 0.8),
                (point[0] + normal[0] * 0.8, point[1] + normal[1] * 0.8),
                dxfattribs={"layer": LAYER_STATION})
            msp.add_text(
                f"{station:0.0f}",
                height=0.6,
                dxfattribs={"layer": LAYER_TEXT},
            ).set_placement((point[0] + normal[0] * 0.8,
                             point[1] + normal[1] * 0.8))
    out = stage_dir(config, "eje") / "out" / "axis_plan.dxf"
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.saveas(out)
    report = {
        "ok": True,
        "dxf": str(out),
        "main_length": main["length"],
        "branches": [chain["length"] for chain in branches],
        "station_zero": main["points"][0],
        "road_triangles": len(triangles),
    }
    write_status(config, "eje", True, "eje en planta", report)
    (out.parent / "axis_plan.report.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return report


def build_profile(config: PipelineConfig, interval: float = 1.0,
                  exaggeration: float = 10.0) -> dict:
    """Dibuja el perfil longitudinal del eje sobre la carretera."""
    root = Path(config.project.root)
    axis = _read(root / "stages" / "02_eje" / "out" / "axis_probe.json")
    probe = _read(root / "stages" / "05_acabados" / "out" / "probe_all.json")
    chains = _main_chain(axis.get("lines", []))
    if not chains:
        write_status(config, "eje", False, "no se encontro el eje")
        return {"ok": False, "error": "sin eje"}
    main = chains[0]
    stations = np.arange(0.0, main["length"] + 1e-9, interval)
    profiles = _profiles(probe, main, [float(s) for s in stations], 6.0)
    if not profiles:
        write_status(config, "eje", False, "sin perfil de carretera")
        return {"ok": False, "error": "sin perfil"}
    doc = ezdxf.new("R2010")
    _setup(doc)
    msp = doc.modelspace()
    levels = []
    for station in sorted(profiles):
        offsets, elevation = profiles[station]
        levels.append((float(station), float(np.nanmax(elevation))))
    if not levels:
        write_status(config, "eje", False, "sin perfil")
        return {"ok": False, "error": "sin perfil"}
    zmin = min(point[1] for point in levels)
    base = zmin - 1.0
    points = [(station, (z - base) * exaggeration)
              for station, z in levels]
    if len(points) >= 2:
        msp.add_lwpolyline(points, dxfattribs={"layer": LAYER_AXIS})
    for station, z in levels:
        y = (z - base) * exaggeration
        msp.add_line((station, y - 1.0), (station, y + 1.0),
                     dxfattribs={"layer": LAYER_STATION})
        if int(round(station)) % 20 == 0:
            msp.add_text(
                f"S{station:0.0f} +{z:0.2f}",
                height=0.5,
                dxfattribs={"layer": LAYER_TEXT},
            ).set_placement((station, y + 1.2))
    level = math.ceil(zmin / 0.5) * 0.5
    zmax = max(z for _, z in levels)
    while level <= zmax + 1e-9:
        y = (level - base) * exaggeration
        msp.add_line((0.0, y), (main["length"], y),
                     dxfattribs={"layer": LAYER_STATION})
        msp.add_text(f"+{level:0.2f}", height=0.5,
                     dxfattribs={"layer": LAYER_TEXT}).set_placement(
                         (-8.0, y))
        level += 0.5
    out = stage_dir(config, "eje") / "out" / "axis_profile.dxf"
    doc.saveas(out)
    report = {
        "ok": True,
        "dxf": str(out),
        "points": len(points),
        "station_max": main["length"],
        "z_min": zmin,
        "z_max": zmax,
        "exaggeration": exaggeration,
    }
    (out.parent / "axis_profile.report.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return report
