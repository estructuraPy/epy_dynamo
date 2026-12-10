"""Render a side-by-side appearance comparison (reference vs delivery)."""

from __future__ import annotations

import json
import tempfile
from io import BytesIO
from pathlib import Path

PAGE_WIDTH = 1188.0
PAGE_HEIGHT = 560.0
VIEW_HALF = 11.5
VIEW_TOP = 2.5
VIEW_BOTTOM = -3.3


def _preview_colors(doc) -> None:
    """Make ACI 7 legible on white without changing the saved DXF."""
    for layer in doc.layers:
        if int(layer.dxf.get("color", 7)) == 7:
            layer.dxf.color = 250
    for entity in doc.modelspace():
        try:
            if int(entity.dxf.get("color", 256)) == 7:
                entity.dxf.color = 250
        except Exception:
            continue


def _inside(entity, box) -> bool:
    from ezdxf import bbox

    extents = bbox.extents([entity])
    if not extents.has_data:
        return False
    center = extents.center
    xmin, xmax, ymin, ymax = box
    return xmin <= center.x <= xmax and ymin <= center.y <= ymax


def _render_crop(doc, box, target: Path, width_mm: float = 300.0) -> Path:
    from ezdxf.addons.drawing import Frontend, RenderContext
    from ezdxf.addons.drawing.config import (
        BackgroundPolicy,
        ColorPolicy,
        Configuration,
        HatchPolicy,
    )
    from ezdxf.addons.drawing.layout import Margins, Page, Settings, Units
    from ezdxf.addons.drawing.pymupdf import PyMuPdfBackend

    _preview_colors(doc)
    msp = doc.modelspace()
    frame = msp.add_lwpolyline(
        [(box[0], box[2]), (box[1], box[2]),
         (box[1], box[3]), (box[0], box[3])],
        close=True,
        dxfattribs={"layer": "0", "color": 7, "lineweight": 0})
    entities = [entity for entity in msp if _inside(entity, box)]
    entities.append(frame)
    backend = PyMuPdfBackend()
    backend.configure(Configuration(
        background_policy=BackgroundPolicy.WHITE,
        custom_bg_color="#ffffff",
        color_policy=ColorPolicy.COLOR,
        hatch_policy=HatchPolicy.NORMAL,
    ))
    backend.set_background("#ffffff")
    Frontend(RenderContext(doc), backend).draw_entities(entities)
    backend.finalize()
    frame.destroy()
    span_x = box[1] - box[0]
    span_y = box[3] - box[2]
    height_mm = max(20.0, width_mm * span_y / max(span_x, 1e-9))
    page = Page(width=width_mm, height=height_mm, units=Units.mm,
                margins=Margins(0, 0, 0, 0))
    png = backend.get_pixmap_bytes(
        page,
        settings=Settings(fit_page=True, max_stroke_width=0.7,
                          min_stroke_width=0.15),
        dpi=120)
    from PIL import Image

    image = Image.open(BytesIO(png)).convert("RGB")
    image.save(target, "JPEG", quality=85, optimize=True)
    return target


def render_comparison_pdf(index_path: Path, out_dxf: Path,
                          reference_dir: Path,
                          out_pdf: Path) -> Path:
    """Write one page per section: reference crop above, delivery below."""
    import ezdxf
    import fitz

    payload = json.loads(Path(index_path).read_text(encoding="utf-8-sig"))
    sections = payload.get("sections", [])
    if not sections:
        raise ValueError("el índice no trae secciones")
    out_pdf.parent.mkdir(parents=True, exist_ok=True)
    delivery = ezdxf.readfile(str(out_dxf))
    reference_docs: dict[str, object] = {}
    pdf = fitz.open()
    with tempfile.TemporaryDirectory(prefix="epy_dyn_render_") as tmp:
        work = Path(tmp)
        for index, section in enumerate(sections):
            number = int(section.get("number") or index + 1)
            label = str(section.get("label")
                        or f"{number}-{number}")
            sheet = str(section.get("sheet") or "")
            anchor = [float(value) for value in section.get("anchor", [0, 0])]
            y0 = -index * 30.0
            ref_box = (anchor[0] - VIEW_HALF * 1000.0,
                       anchor[0] + VIEW_HALF * 1000.0,
                       anchor[1] + VIEW_BOTTOM * 1000.0,
                       anchor[1] + VIEW_TOP * 1000.0)
            del_box = (-VIEW_HALF, VIEW_HALF,
                       y0 + VIEW_BOTTOM, y0 + VIEW_TOP)
            ref_doc = reference_docs.get(sheet)
            if ref_doc is None:
                ref_path = next(Path(reference_dir).rglob(
                    sheet + ".dxf"), None)
                if ref_path is None:
                    continue
                ref_doc = ezdxf.readfile(str(ref_path))
                reference_docs[sheet] = ref_doc
            top = _render_crop(ref_doc, ref_box,
                               work / f"ref_{index}.jpg")
            bottom = _render_crop(delivery, del_box,
                                  work / f"del_{index}.jpg")
            page = pdf.new_page(width=PAGE_WIDTH, height=PAGE_HEIGHT)
            page.insert_text(
                (36, 24),
                f"REVIT DXF (referencia) — sección {label} [{sheet}]",
                fontsize=9, fontname="helv")
            page.insert_image(fitz.Rect(36, 32, 1152, 272),
                              filename=str(top))
            page.insert_text(
                (36, 300),
                f"ENTREGA ePy Dynamo (DXF, colores ACI) — {label}",
                fontsize=9, fontname="helv")
            page.insert_image(fitz.Rect(36, 308, 1152, 548),
                              filename=str(bottom))
    pdf.save(str(out_pdf))
    pdf.close()
    return out_pdf
