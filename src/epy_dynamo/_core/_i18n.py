"""Small translation surface for the GUI shell and the guide."""

from __future__ import annotations

import os
from collections.abc import Callable

__all__ = [
    "LANGUAGES",
    "current_language",
    "on_language_changed",
    "set_language",
    "tr",
]

LANGUAGES = {"en": "English", "es": "Español"}

_lang = (
    "es"
    if os.environ.get("EPY_DYNAMO_LANGUAGE", "es").lower().startswith("es")
    else "en"
)
_callbacks: list[Callable[[], None]] = []

_EN = {
    "app": "ePy Dynamo",
    "Main": "Main",
    "Run...": "Run...",
    "File": "File",
    "View": "View",
    "Help": "Help",
    "Language": "Language",
    "Guide": "Guide",
    "Open...": "Open...",
    "Save": "Save",
    "Save as...": "Save as...",
    "Quit": "Quit",
    "Run pipeline": "Run pipeline",
    "Run": "Run",
    "Stop": "Stop",
    "Verify": "Verify",
    "Open output": "Open output",
    "Ready": "Ready",
    "Step by step": "Step by step",
    "About ePy Dynamo": "About ePy Dynamo",
    "Pipeline (*.epyson);;All files (*)": (
        "Pipeline (*.epyson);;All files (*)"
    ),
    "Project": "Project",
    "Source folder": "Source folder",
    "Workspace": "Workspace",
    "Revit model": "Revit model",
    "Revit 2026": "Revit 2026",
    "Revit executable": "Revit executable",
    "Export setup": "Export setup",
    "Shared coordinates": "Shared coordinates",
    "Views": "Views",
    "View name": "View name",
    "Create if missing": "Create if missing",
    "Categories": "Categories",
    "Civil 3D 2027": "Civil 3D 2027",
    "Civil executable": "Civil executable",
    "Metric template": "Metric template",
    "Source DWG": "Source DWG",
    "Road layer": "Road layer",
    "Topo layer": "Topo layer",
    "Axis handle": "Axis handle",
    "Road surface": "Road surface",
    "Topography surface": "Topography surface",
    "Minimum normal Z": "Minimum normal Z",
    "Axis layer": "Axis layer",
    "Axis": "Axis",
    "Paver material": "Paver material",
    "Method": "Method",
    "Smooth": "Smooth",
    "Simplify": "Simplify",
    "Minimum aspect": "Minimum aspect",
    "Sampling": "Sampling",
    "Station interval": "Station interval",
    "Left swath": "Left swath",
    "Right swath": "Right swath",
    "Stages": "Stages",
    "Export views": "Export views",
    "Build TIN": "Build TIN",
    "Sections": "Sections",
    "Status": "Status",
    "Log": "Log",
    "Axis preview": "Axis preview",
    "Preview axis": "Preview axis",
    "Save the pipeline file to run it.": ("Save the pipeline file to run it."),
    "Pipeline finished.": "Pipeline finished.",
    "Pipeline finished with errors.": "Pipeline finished with errors.",
    "Saving...": "Saving...",
    "Saved.": "Saved.",
    "Could not save: {error}": "Could not save: {error}",
    "Could not open: {error}": "Could not open: {error}",
    "Open pipeline": "Open pipeline",
    "prerequisites": "prerequisites",
    "ok": "ok",
    "missing": "missing",
    "Run the whole pipeline, or one stage.": (
        "Run the whole pipeline, or one stage."
    ),
    "Open a pipeline": "Open a pipeline",
    "Choose the workspace and the model.": (
        "Choose the workspace and the model."
    ),
    "Export": "Export",
    "Run Dynamo to export the DWG views.": (
        "Run Dynamo to export the DWG views."
    ),
    "Build": "Build",
    "Create the TIN and the axis.": "Create the TIN and the axis.",
    "Sample": "Sample",
    "Generate the sections.": "Generate the sections.",
    "Review": "Review",
    "Verify the outputs and the log.": "Verify the outputs and the log.",
    "Prepare": "Prepare",
    "Deliver": "Deliver",
    "Dynamo pipeline: Revit to Civil 3D.": (
        "Dynamo pipeline: Revit to Civil 3D."
    ),
    "Workspace folder": "Workspace folder",
    "Model file": "Model file",
}

_ES = {
    "app": "ePy Dynamo",
    "Main": "Principal",
    "Run...": "Ejecutando...",
    "File": "Archivo",
    "View": "Ver",
    "Help": "Ayuda",
    "Language": "Idioma",
    "Guide": "Guía",
    "Open...": "Abrir...",
    "Save": "Guardar",
    "Save as...": "Guardar como...",
    "Quit": "Salir",
    "Run pipeline": "Ejecutar pipeline",
    "Run": "Ejecutar",
    "Stop": "Detener",
    "Verify": "Verificar",
    "Open output": "Abrir salida",
    "Ready": "Listo",
    "Step by step": "Paso a paso",
    "About ePy Dynamo": "Acerca de ePy Dynamo",
    "Pipeline (*.epyson);;All files (*)": (
        "Pipeline (*.epyson);;Todos los archivos (*)"
    ),
    "Project": "Proyecto",
    "Source folder": "Carpeta de origen",
    "Workspace": "Espacio de trabajo",
    "Revit model": "Modelo de Revit",
    "Revit 2026": "Revit 2026",
    "Revit executable": "Ejecutable de Revit",
    "Export setup": "Configuración de exportación",
    "Shared coordinates": "Coordenadas compartidas",
    "Views": "Vistas",
    "View name": "Nombre de vista",
    "Create if missing": "Crear si falta",
    "Categories": "Categorías",
    "Civil 3D 2027": "Civil 3D 2027",
    "Civil executable": "Ejecutable de Civil 3D",
    "Metric template": "Plantilla métrica",
    "Road surface": "Superficie de carretera",
    "Topography surface": "Superficie de topografía",
    "Minimum normal Z": "Normal Z mínima",
    "Axis layer": "Capa del eje",
    "Axis": "Eje",
    "Paver material": "Material del adoquín",
    "Method": "Método",
    "Smooth": "Suavizado",
    "Simplify": "Simplificación",
    "Minimum aspect": "Relación de aspecto mínima",
    "Sampling": "Muestreo",
    "Station interval": "Intervalo de estaciones",
    "Left swath": "Banda izquierda",
    "Right swath": "Banda derecha",
    "Stages": "Etapas",
    "Export views": "Exportar vistas",
    "Build TIN": "Construir TIN",
    "Sections": "Secciones",
    "Status": "Estado",
    "Log": "Registro",
    "Axis preview": "Vista del eje",
    "Preview axis": "Probar eje",
    "Save the pipeline file to run it.": (
        "Guarde el archivo del pipeline para ejecutarlo."
    ),
    "Pipeline finished.": "Pipeline terminado.",
    "Pipeline finished with errors.": "Pipeline terminado con errores.",
    "Saving...": "Guardando...",
    "Saved.": "Guardado.",
    "Could not save: {error}": "No se pudo guardar: {error}",
    "Could not open: {error}": "No se pudo abrir: {error}",
    "Open pipeline": "Abrir pipeline",
    "prerequisites": "requisitos",
    "ok": "ok",
    "missing": "falta",
    "Run the whole pipeline, or one stage.": (
        "Ejecute todo el pipeline o una etapa."
    ),
    "Open a pipeline": "Abrir un pipeline",
    "Choose the workspace and the model.": (
        "Elija el espacio de trabajo y el modelo."
    ),
    "Export": "Exportar",
    "Run Dynamo to export the DWG views.": (
        "Ejecute Dynamo para exportar las vistas DWG."
    ),
    "Build": "Construir",
    "Create the TIN and the axis.": "Cree la TIN y el eje.",
    "Sample": "Muestrear",
    "Generate the sections.": "Genere las secciones.",
    "Review": "Revisar",
    "Verify the outputs and the log.": (
        "Verifique las salidas y el registro."
    ),
    "Prepare": "Preparar",
    "Deliver": "Entregar",
    "Dynamo pipeline: Revit to Civil 3D.": (
        "Pipeline Dynamo: de Revit a Civil 3D."
    ),
    "Workspace folder": "Carpeta del pipeline",
    "Model file": "Archivo del modelo",
}


def current_language() -> str:
    """Return the active UI language."""
    return _lang


def set_language(code: str) -> None:
    """Switch the active language and relabel every registered widget."""
    global _lang
    if code not in LANGUAGES or code == _lang:
        return
    _lang = code
    for callback in tuple(_callbacks):
        callback()


def on_language_changed(callback: Callable[[], None]) -> None:
    """Register a relabel callback."""
    _callbacks.append(callback)


def tr(key: str, **values: object) -> str:
    """Return one localized string, formatted with the given values."""
    table = _ES if _lang == "es" else _EN
    label = table.get(key, key)
    return label.format(**values) if values else label

