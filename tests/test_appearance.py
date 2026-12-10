"""Appearance: ACI layers, lineweights, hatches and annotations."""

from __future__ import annotations

import json

import ezdxf

from epy_dynamo._autonomy import appearance, terrain


def _one_section_payload():
    return {
        "count": 1,
        "numbers": [1],
        "gaps": [],
        "layers": appearance.finalize_layer_table({
            "A-DETL-THIN": {"color": 151, "lineweight": 18},
            "A-DETL-GENF": {"color": 92, "lineweight": 18},
        }),
        "sections": [{
            "number": 1,
            "label": "1-1",
            "sheet": "C-301",
            "frame": [0, 16000, 20000, 23500],
            "anchor": [0, 0],
            "lines": 5,
            "hatches": 1,
            "patterns": ["FP_5"],
            "geometry": [
                [-2.0, 0.0, 2.0, 0.0],
                [-1.0, -1.0, -1.0, 0.0],
                [1.0, -1.0, 1.0, 0.0],
                [-2.0, -1.0, 2.0, -1.0],
                [0.0, -1.0, 0.0, 0.0],
            ],
            "geometry_styles": ["A-DETL-THIN"] * 5,
            "fills": [{
                "pattern": "FP_5",
                "solid": False,
                "color": 7,
                "loops": [[[0.0, 0.0], [1.0, 0.0],
                           [1.0, 1.0], [0.0, 1.0]]],
                "lines": [[45.0, [0.0, 0.0], [0.5, 0.5],
                           [0.1, -0.1]]],
                "layer": "A-DETL-GENF",
                "scale": 1.0,
                "angle": 0.0,
                "lineweight": -1,
            }],
            "annotations": [
                {"kind": "mtext", "layer": "G-ANNO-DIMS",
                 "color": 256, "lineweight": -1,
                 "position": [0.0, 1.0], "text": "2.00%",
                 "height": 0.15, "rotation": 0.0, "attachment": 1},
                {"kind": "line", "layer": "G-ANNO-DIMS",
                 "color": 256, "lineweight": -1,
                 "points": [-0.5, 0.5, 0.5, 0.5]},
            ],
        }],
    }

def test_layer_table_and_ensure_layers(tmp_path):
    ref = tmp_path / "ref"
    ref.mkdir()
    doc = ezdxf.new("R2010")
    doc.layers.add("A-DETL-THIN", color=151, lineweight=18)
    doc.layers.add("A-DETL-GENF", color=92, lineweight=18)
    doc.layers.add("G-ANNO-NPLT", color=191, lineweight=-3)
    doc.layers.get("G-ANNO-NPLT").dxf.plot = 0
    doc.saveas(ref / "C-301.dxf")

    table = appearance.read_layer_table(ref)
    assert table["A-DETL-THIN"]["color"] == 151
    assert table["A-DETL-THIN"]["lineweight"] == 18

    target = ezdxf.new("R2010")
    styles = appearance.ensure_layers(target, table)
    assert styles["A-DETL-GENF"]["color"] == 92
    layer = target.layers.get("A-DETL-THIN")
    assert layer.dxf.color == 151
    assert layer.dxf.lineweight == 18
    assert target.layers.get("G-ANNO-NPLT").dxf.plot == 0
    assert target.layers.get("G-ANNO-DIMS").dxf.color == 111
    assert target.layers.get("G-ANNO-TTLB").dxf.color == 6


def test_translate_pattern_definition_only_moves_the_base():
    rows = appearance.translate_pattern_definition(
        [[45.0, [1.0, 2.0], [0.5, 0.5], [0.1, -0.1]]], -30.0)
    assert rows == [[45.0, [1.0, -28.0], [0.5, 0.5], [0.1, -0.1]]]
    assert appearance.translate_pattern_definition(None, 0.0) == []


def test_collect_annotations_assigns_the_nearest_frame():
    doc = ezdxf.new("R2010")
    msp = doc.modelspace()
    sections = [
        {"number": 1, "frame": [0, 16000, 20000, 23500],
         "anchor": [8000, 20000]},
        {"number": 2, "frame": [20000, 36000, 20000, 23500],
         "anchor": [28000, 20000]},
    ]
    msp.add_mtext("2.00%", dxfattribs={
        "layer": "G-ANNO-DIMS", "char_height": 150,
        "insert": (8000, 20500)})
    msp.add_mtext("2.00%", dxfattribs={
        "layer": "G-ANNO-DIMS", "char_height": 150,
        "insert": (28000, 20500)})
    msp.add_mtext("0.00", dxfattribs={
        "layer": "G-ANNO-TEXT", "char_height": 150,
        "insert": (8000, 18000)})
    msp.add_mtext("NO PLOT", dxfattribs={
        "layer": "G-ANNO-NPLT", "char_height": 150,
        "insert": (8000, 20200)})
    msp.add_line((0, 20000), (16000, 20000),
                 dxfattribs={"layer": "A-FLOR-LEVL"})
    msp.add_line((7000, 20400), (9000, 20400),
                 dxfattribs={"layer": "G-ANNO-DIMS"})

    result = appearance.collect_annotations(msp, sections)
    assert len(result[1]) == 3
    assert len(result[2]) == 1
    kinds = sorted((row["kind"], row["layer"]) for row in result[1])
    assert kinds == [("line", "G-ANNO-DIMS"),
                     ("mtext", "G-ANNO-DIMS"),
                     ("mtext", "G-ANNO-TEXT")]
    text = next(row for row in result[1] if row["layer"] == "G-ANNO-TEXT")
    assert text["position"] == [0.0, -2.0]


def test_write_real_sections_keeps_geometry_and_styles(tmp_path):
    index = tmp_path / "index.epyx"
    out = tmp_path / "sections.dxf"
    payload = _one_section_payload()
    index.write_text(json.dumps(payload), encoding="utf-8")
    written = terrain.write_real_sections(index, None, out)
    assert written["drawn"] == 1
    assert written["fills"] == 1
    assert written["annotations"] == 2
    assert written["pattern_failures"] == 0

    doc = ezdxf.readfile(str(out))
    assert doc.layers.get("A-DETL-THIN").dxf.color == 151
    assert doc.layers.get("A-DETL-GENF").dxf.lineweight == 18
    assert doc.layers.get("G-ANNO-NPLT").dxf.plot == 0
    msp = doc.modelspace()
    lines = [entity for entity in msp if entity.dxftype() == "LINE"]
    assert len(lines) == 6
    assert all(entity.dxf.color == 256 for entity in lines)
    assert all(entity.dxf.lineweight == -1 for entity in lines)
    hatches = [entity for entity in msp if entity.dxftype() == "HATCH"]
    assert len(hatches) == 1
    hatch = hatches[0]
    assert hatch.dxf.layer == "A-DETL-GENF"
    assert hatch.dxf.pattern_name == "FP_5"
    assert hatch.dxf.color == 7
    texts = [entity for entity in msp if entity.dxftype() in ("TEXT", "MTEXT")]
    layers = {entity.dxf.layer for entity in texts}
    assert "G-ANNO-DIMS" in layers
    assert "G-ANNO-TTLB" in layers
    assert "G-ANNO-NPLT" in layers
    fingerprint = appearance.geometry_fingerprint(out)
    assert fingerprint["lines"] == 5
    assert fingerprint["hatches"] == 1


def test_index_fingerprint_ignores_appearance_fields():
    base = {
        "sections": [{
            "number": 1,
            "geometry": [[0, 0, 1, 0]],
            "fills": [{"pattern": "FP_5", "solid": False, "color": 7,
                       "loops": [[[0, 0], [1, 0], [1, 1]]]}],
        }],
    }
    with_appearance = json.loads(json.dumps(base))
    with_appearance["layers"] = {"A-DETL-THIN": {"color": 151}}
    with_appearance["sections"][0]["annotations"] = [{"kind": "line"}]
    with_appearance["sections"][0]["geometry_styles"] = ["A-DETL-THIN"]
    assert (appearance.index_geometry_fingerprint(base)
            == appearance.index_geometry_fingerprint(with_appearance))

def test_render_sheets_pdf(tmp_path):
    import pytest

    pytest.importorskip("fitz")
    pytest.importorskip("PIL")
    from epy_dynamo._autonomy import appearance_render

    index = tmp_path / "index.epyx"
    dxf = tmp_path / "sections.dxf"
    index.write_text(json.dumps(_one_section_payload()), encoding="utf-8")
    terrain.write_real_sections(index, None, dxf)
    pdf = appearance_render.render_sheets_pdf(
        index, dxf, tmp_path / "planos.pdf")
    assert pdf.exists()
    assert pdf.stat().st_size > 1000
    import fitz

    doc = fitz.open(pdf)
    assert doc.page_count == 1
    doc.close()

def test_index_shape_match_allows_datum_shift_only():
    payload = _one_section_payload()
    shifted = json.loads(json.dumps(payload))
    for section in shifted["sections"]:
        section["anchor"][1] -= 0.1
        for row in section["geometry"]:
            row[1] += 0.1
            row[3] += 0.1
        for fill in section["fills"]:
            for loop in fill["loops"]:
                for point in loop:
                    point[1] += 0.1
    assert appearance.index_shape_match(payload, shifted)["matched"]

    recolored = json.loads(json.dumps(payload))
    recolored["sections"][0]["fills"][0]["pattern"] = "FP_99"
    recolored["sections"][0]["fills"][0]["color"] = 250
    assert appearance.index_shape_match(payload, recolored)["matched"]

    changed = json.loads(json.dumps(payload))
    changed["sections"][0]["geometry"][0][1] += 0.01
    assert not appearance.index_shape_match(payload, changed)["matched"]


def test_geometry_shape_match_allows_datum_shift(tmp_path):
    base = _one_section_payload()
    shifted = json.loads(json.dumps(base))
    for section in shifted["sections"]:
        section["anchor"][1] -= 0.1
        for row in section["geometry"]:
            row[1] += 0.1
            row[3] += 0.1
        for fill in section["fills"]:
            for loop in fill["loops"]:
                for point in loop:
                    point[1] += 0.1
    first = tmp_path / "first.epyx"
    second = tmp_path / "second.epyx"
    first.write_text(json.dumps(base), encoding="utf-8")
    second.write_text(json.dumps(shifted), encoding="utf-8")
    first_dxf = tmp_path / "first.dxf"
    second_dxf = tmp_path / "second.dxf"
    terrain.write_real_sections(first, None, first_dxf)
    terrain.write_real_sections(second, None, second_dxf)
    assert appearance.geometry_shape_match(first_dxf, second_dxf)["matched"]
