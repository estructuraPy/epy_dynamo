# ePy Dynamo

Interfaz de la suite ePy para el pipeline **Revit 2026 → Civil 3D 2027**:
exporta las vistas 3D a DWG, construye las superficies TIN, deriva el eje
del paso vehicular a partir de la huella de `Adoquín A1`, y genera las
líneas de muestreo y las secciones.

## Uso

```bash
epy_dynamo
```

La ventana abre el documento `pipeline.epyson` de la máquina (o el que se
le pase):

```bash
epy_dynamo C:\ruta\pipeline.epyson
```

También acepta los verbos de la suite:

```bash
epy_dynamo --register
epy_dynamo --unregister
epy_dynamo --run C:\ruta\pipeline.epyson --stage all
epy_dynamo --verify C:\ruta\pipeline.epyson
```

## Qué hace la ventana

- Edita el documento `epyson`: rutas, vistas y categorías de Revit,
  superficies y muestreo de Civil 3D, método del eje y etapas.
- Muestra los requisitos (Revit, Civil 3D, grafos, runners) antes de
  ejecutar.
- Permite usar un **DWG fuente con eje explícito**: `source_dwg`,
  `layer_axis` o `axis_handle`; si el DWG trae el 3D, se puede omitir
  Revit.
- Lanza `scripts/run_pipeline.ps1` y transmite su registro en vivo.
- Verifica los DWG, `Civil3D_TIN.dwg` y los reportes antes de decir que
  terminó.
- Dibuja la huella y el eje (`medial_axis`, `slices`, `pca`, `manual` o
  `explicit`) para revisarlos antes de generar las secciones; si solo hay
  eje, lo dibuja sin huella.

## Evaluación de la generación

La calibración contra el ZIP (`C-301..C-305`) sigue las instrucciones de
[`docs/EVALUACION_GENERACION.md`](docs/EVALUACION_GENERACION.md): el perfil
se toma en el **centro de la calzada, en el punto más alto (corona)**; el
datum vertical se ancla a ese centro; se mide el % de puntos dentro de 2 cm
sobre los puntos cubiertos y la meta es ≥ 90 % (≥ 25/27) con geometría y
presentación.

## Relación con el pipeline

La app es el panel de control; el trabajo pesado vive en el workspace
`dynamo/pipeline` (configuración, grafos Dynamo, runners y orquestador).
Los grafos `.dyn` son la ruta manual y el runner headless es la ruta
automática; ambos leen el mismo `pipeline.epyson`.

## Suite

Se registra en ePy Studio con `register: "none"` (no reclama tipos de
archivo; `.epyson` es compartido) y usa el `AppHeader` estándar, la guía
paso a paso y los temas de `epy_export`.
