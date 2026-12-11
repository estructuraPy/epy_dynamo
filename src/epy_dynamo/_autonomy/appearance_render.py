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


PLOT_COLORS = {
    "A-DETL-THIN": 250,
    "A-DETL-GENF": 250,
    "A-DETL-GRID": 250,
    "A-FLOR-LEVL": 250,
    "G-ANNO-DIMS": 250,
    "G-ANNO-TEXT": 250,
    "G-ANNO-TTLB": 250,
    "C-ROAD": 250,
    "C-TOPO": 250,
}

HIDE_PLOT_LAYERS = ("G-ANNO-NPLT", "Defpoints", "C-TOPO", "C-TOPO-PATT",
                    "C-TOPO-HDLN", "C-TOPO-SDVS", "TERRENO")


def _preview_colors(doc, plot_style: bool = False) -> None:
    """Make ACI 7 legible on white without changing the saved DXF."""
    for layer in doc.layers:
        name = str(layer.dxf.name)
        if plot_style and name in PLOT_COLORS:
            layer.dxf.color = PLOT_COLORS[name]
        elif int(layer.dxf.get("color", 7)) == 7:
            layer.dxf.color = 250
    ann_layers = ("G-ANNO-TEXT", "G-ANNO-DIMS", "A-FLOR-LEVL",
                  "G-ANNO-TTLB")
    for entity in doc.modelspace():
        try:
            c = int(entity.dxf.get("color", 256))
            if c == 7:
                entity.dxf.color = 250
            elif plot_style and str(entity.dxf.layer) in ann_layers:
                entity.dxf.color = 256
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


def _render_crop(doc, box, target: Path, width_mm: float = 300.0,
                 hide_layers: tuple[str, ...] = ("G-ANNO-NPLT",
                                                 "Defpoints"),
                 plot_style: bool = False, as_png: bool = False,
                 dpi: int = 120) -> Path:
    from ezdxf.addons.drawing import Frontend, RenderContext
    from ezdxf.addons.drawing.config import (
        BackgroundPolicy,
        ColorPolicy,
        Configuration,
        HatchPolicy,
    )
    from ezdxf.addons.drawing.layout import Margins, Page, Settings, Units
    from ezdxf.addons.drawing.pymupdf import PyMuPdfBackend

    _preview_colors(doc, plot_style=plot_style)
    try:
        import os as _os
        _bold = "arialbd.ttf"
        if _os.path.isfile(_os.path.join(
                _os.environ.get("WINDIR", "C:\\Windows"), "Fonts", _bold)):
            for _style in doc.styles:
                try:
                    _style.dxf.font = _bold
                except Exception:
                    pass
    except Exception:
        pass
    msp = doc.modelspace()
    frame = msp.add_lwpolyline(
        [(box[0], box[2]), (box[1], box[2]),
         (box[1], box[3]), (box[0], box[3])],
        close=True,
        dxfattribs={"layer": "0", "color": 7, "lineweight": 0})
    entities = [entity for entity in msp
                if _inside(entity, box)
                and str(entity.dxf.layer) not in hide_layers]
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
        dpi=dpi)
    from PIL import Image

    image = Image.open(BytesIO(png)).convert("RGB")
    if as_png:
        image.save(target, "PNG")
    else:
        image.save(target, "JPEG", quality=92, optimize=True)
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
            _vbox = _validation_box(section)
            if _vbox is None:
                _vbox = (-VIEW_HALF, VIEW_HALF, VIEW_BOTTOM, VIEW_TOP)
            ref_box = (anchor[0] + _vbox[0] * 1000.0,
                       anchor[0] + _vbox[1] * 1000.0,
                       anchor[1] + _vbox[2] * 1000.0,
                       anchor[1] + _vbox[3] * 1000.0)
            del_box = (_vbox[0], _vbox[1], y0 + _vbox[2], y0 + _vbox[3])
            ref_doc = reference_docs.get(sheet)
            if ref_doc is None:
                ref_path = next(Path(reference_dir).rglob(
                    sheet + ".dxf"), None)
                if ref_path is None:
                    continue
                ref_doc = ezdxf.readfile(str(ref_path))
                reference_docs[sheet] = ref_doc
            _hide = ("G-ANNO-NPLT", "Defpoints", "C-TOPO",
                     "C-TOPO-PATT", "C-TOPO-HDLN", "C-TOPO-SDVS",
                     "TERRENO")
            top = _render_crop(
                ref_doc, ref_box, work / f"ref_{index}.png",
                width_mm=300.0, hide_layers=_hide, as_png=False,
                dpi=150)
            bottom = _render_crop(
                delivery, del_box, work / f"del_{index}.png",
                width_mm=300.0, hide_layers=_hide, as_png=False,
                dpi=150)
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


SHEET_WIDTH = 1190.55
SHEET_HEIGHT = 841.89
SHEET_MARGIN = 28.0
SHEET_HEADER = 30.0
SHEET_BLOCK = 105.0
SHEET_GAP = 10.0
PROJECT = "PASEO DE LOS ESTUDIANTES"
PROJECT_SUB = "AMPLIACIÓN DE BULEVAR"
PROJECT_ADDR = "CALLE 9 ENTRE AV14 Y AV20"
PROJECT_DATE = "ABRIL 2026"


def _sheet_block(page, number: int, total: int, scale: int) -> None:
    x0 = SHEET_MARGIN
    x1 = SHEET_WIDTH - SHEET_MARGIN
    y1 = SHEET_HEIGHT - SHEET_MARGIN
    y0 = y1 - SHEET_BLOCK
    page.draw_rect((x0, y0, x1, y1), color=(0, 0, 0),
                   width=0.6)
    page.draw_line((x0 + 300, y0), (x0 + 300, y1),
                   color=(0, 0, 0), width=0.4)
    page.insert_text((x0 + 8, y0 + 18), "SECCIONES TRANSVERSALES",
                     fontsize=10, fontname="hebo")
    page.insert_text((x0 + 8, y0 + 34), PROJECT,
                     fontsize=7, fontname="helv")
    page.insert_text((x0 + 8, y0 + 46), PROJECT_SUB,
                     fontsize=6, fontname="helv")
    page.insert_text((x0 + 8, y0 + 58), PROJECT_ADDR,
                     fontsize=6, fontname="helv")
    page.insert_text((x0 + 8, y0 + 78), "PROVINCIA SAN JOSÉ  ·  "
                     "CANTÓN SAN JOSÉ  ·  DISTRITO CATEDRAL",
                     fontsize=5, fontname="helv")
    page.insert_text((x0 + 315, y0 + 18), "LÁMINA", fontsize=5,
                     fontname="hebo")
    page.insert_text((x0 + 360, y0 + 18), f"{number:02d}/{total:02d}",
                     fontsize=6, fontname="helv")
    page.insert_text((x0 + 315, y0 + 34), "ESCALA", fontsize=5,
                     fontname="hebo")
    page.insert_text((x0 + 360, y0 + 34), f"1:{scale}",
                     fontsize=6, fontname="helv")
    page.insert_text((x0 + 315, y0 + 50), "FECHA", fontsize=5,
                     fontname="hebo")
    page.insert_text((x0 + 360, y0 + 50), PROJECT_DATE,
                     fontsize=6, fontname="helv")
    page.insert_text((x0 + 315, y0 + 66), "DISEÑO", fontsize=5,
                     fontname="hebo")
    page.insert_text((x0 + 360, y0 + 66), "ePy Dynamo",
                     fontsize=6, fontname="helv")
    page.insert_text((x0 + 315, y0 + 82),
                     "APARIENCIA: ACI / línea negra (CTB externo)",
                     fontsize=4.2, fontname="helv")


def render_sheets_pdf(index_path: Path, out_dxf: Path,
                      out_pdf: Path, per_sheet: int = 3,
                      scale: int = 75) -> Path:
    """Lay out the delivery sections on A3 sheets (1 x 3 per page)."""
    import ezdxf
    import fitz

    payload = json.loads(Path(index_path).read_text(encoding="utf-8-sig"))
    sections = payload.get("sections", [])
    if not sections:
        raise ValueError("el índice no trae secciones")
    out_pdf.parent.mkdir(parents=True, exist_ok=True)
    delivery = ezdxf.readfile(str(out_dxf))
    pages = [sections[i:i + per_sheet]
             for i in range(0, len(sections), per_sheet)]
    pdf = fitz.open()
    with tempfile.TemporaryDirectory(prefix="epy_dyn_sheets_") as tmp:
        work = Path(tmp)
        for page_index, chunk in enumerate(pages):
            page = pdf.new_page(width=SHEET_WIDTH, height=SHEET_HEIGHT)
            page.insert_text(
                (SHEET_MARGIN, SHEET_MARGIN - 8),
                "SECCIONES TRANSVERSALES — " + PROJECT,
                fontsize=11, fontname="hebo")
            page.insert_text(
                (SHEET_WIDTH - SHEET_MARGIN - 80, SHEET_MARGIN - 8),
                f"PÁGINA {page_index + 1}/{len(pages)}",
                fontsize=8, fontname="helv")
            usable_w = SHEET_WIDTH - 2 * SHEET_MARGIN
            usable_h = (SHEET_HEIGHT - 2 * SHEET_MARGIN
                        - SHEET_HEADER - SHEET_BLOCK
                        - 2 * SHEET_GAP)
            cell_w = usable_w
            cell_h = usable_h / 3
            for position, section in enumerate(chunk):
                index = page_index * per_sheet + position
                row = position
                x = SHEET_MARGIN
                y = SHEET_MARGIN + SHEET_HEADER + row * (cell_h
                                                         + SHEET_GAP)
                number = int(section.get("number") or index + 1)
                label = str(section.get("label")
                            or f"{number}-{number}")
                sheet = str(section.get("sheet") or "")
                y0 = -index * 30.0
                box = (-10.5, 10.5, y0 - 3.0, y0 + 1.8)
                target = work / f"sheet_{index}.jpg"
                _render_crop(
                    delivery, box, target, width_mm=300.0,
                    hide_layers=("G-ANNO-TTLB",) + HIDE_PLOT_LAYERS,
                    plot_style=True)
                image = fitz.Pixmap(str(target))
                aspect = image.width / max(image.height, 1)
                box_w = cell_w - 8
                box_h = cell_h - 28
                width = box_w
                height = width / aspect
                if height > box_h:
                    height = box_h
                    width = height * aspect
                left = x + (cell_w - width) / 2
                top = y + 24 + (box_h - height) / 2
                page.insert_text((left, y + 11),
                                 f"SECCIÓN TRANSVERSAL {label}",
                                 fontsize=6.5, fontname="hebo")
                page.insert_text((left, y + 20),
                                 f"HOJA {sheet}", fontsize=4.8,
                                 fontname="helv")
                page.insert_image(
                    fitz.Rect(left, top, left + width, top + height),
                    filename=str(target))
                page.draw_rect((x, y, x + cell_w, y + cell_h),
                               color=(0.75, 0.75, 0.75), width=0.25)
                page.insert_text((left + width - 30, top + height - 4),
                                 f"1:{scale}", fontsize=4.5,
                                 fontname="helv")
            _sheet_block(page, page_index + 1, len(pages), scale)
    pdf.save(str(out_pdf))
    pdf.close()
    return out_pdf


def _validation_box(section: dict) -> tuple[float, float, float, float] | None:
    """Tight crop in section-relative meters: geometry, fills and labels."""
    xs: list[float] = []
    zs: list[float] = []
    for row in section.get("geometry") or []:
        xs.extend((float(row[0]), float(row[2])))
        zs.extend((float(row[1]), float(row[3])))
    for fill in section.get("fills") or []:
        for loop in fill.get("loops") or []:
            for point in loop:
                xs.append(float(point[0]))
                zs.append(float(point[1]))
    for ann in section.get("annotations") or []:
        position = ann.get("position") or []
        if len(position) >= 2:
            xs.append(float(position[0]))
            zs.append(float(position[1]))
        points = ann.get("points") or []
        for k in range(0, len(points) - 1, 2):
            xs.append(float(points[k]))
            zs.append(float(points[k + 1]))
        for loop in ann.get("loops") or []:
            for point in loop:
                xs.append(float(point[0]))
                zs.append(float(point[1]))
    if len(xs) < 2 or len(zs) < 2:
        return None
    margin = 0.2
    return (min(xs) - margin, max(xs) + margin,
            min(zs) - margin, max(zs) + margin)


def render_validation_images(index_path: Path, out_dxf: Path,
                             reference_dir: Path, out_dir: Path,
                             width_mm: float = 300.0,
                             dpi: int = 150,
                             numbers: list[int] | None = None) -> dict:
    """Write one reference and one Civil PNG per section, same scale."""
    import ezdxf

    payload = json.loads(Path(index_path).read_text(encoding="utf-8-sig"))
    sections = payload.get("sections", [])
    if not sections:
        raise ValueError("el indice no trae secciones")
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    delivery = ezdxf.readfile(str(out_dxf))
    docs: dict[str, object] = {}
    written: list[str] = []
    for index, section in enumerate(sections):
        box = _validation_box(section)
        if box is None:
            continue
        number = int(section.get("number") or index + 1)
        if numbers is not None and number not in numbers:
            continue
        label = str(section.get("label") or f"{number}-{number}")
        tag = label.replace("-", "_")
        sheet = str(section.get("sheet") or "")
        anchor = [float(value) for value in section.get("anchor", [0, 0])]
        y0 = -index * 30.0
        ref_doc = docs.get(sheet)
        if ref_doc is None:
            ref_path = next(Path(reference_dir).rglob(sheet + ".dxf"), None)
            if ref_path is None:
                continue
            ref_doc = ezdxf.readfile(str(ref_path))
            docs[sheet] = ref_doc
        ref_box = (anchor[0] + box[0] * 1000.0,
                   anchor[0] + box[1] * 1000.0,
                   anchor[1] + box[2] * 1000.0,
                   anchor[1] + box[3] * 1000.0)
        del_box = (box[0], box[1], y0 + box[2], y0 + box[3])
        hide = ("G-ANNO-NPLT", "Defpoints", "C-TOPO", "C-TOPO-PATT",
                "C-TOPO-HDLN", "C-TOPO-SDVS", "TERRENO")
        _render_crop(ref_doc, ref_box, out / f"transversal_{tag}_a.png",
                     width_mm=width_mm, hide_layers=hide,
                     as_png=True, dpi=dpi)
        _render_crop(delivery, del_box, out / f"transversal_{tag}_b.png",
                     width_mm=width_mm, hide_layers=hide,
                     as_png=True, dpi=dpi)
        written.append(tag)
    return {"sections": len(written), "files": written}
