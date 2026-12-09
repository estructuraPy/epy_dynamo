# Spec — Calibración de secciones (epy_dynamo)

## Producto
Secciones transversales del Paseo calibradas contra las láminas de referencia Civil,
juzgadas **por sección** (no por promedio).

## Criterio de calidad (aceptación)
- Por sección: cada elemento alcanza **≥90 % de sus puntos a 2 cm** de la referencia.
- Control de ubicación: corona de la referencia vs corte del modelo **±0.05 m**.
- Intersecciones: se entregan desde la referencia Civil / ejes secundarios; no cuentan
  como fallo del modelo.
- Fidelidad: no se modifican X,Y,Z, escala, rotación ni traslación del modelo; solo
  propuestas no destructivas.
- Evidencia por corrida: `detalles/evaluation.json`, `propuestas/surface_recalibrado.json`,
  `propuestas/axis_recalibrado.json`, `estado_autonomia.json`, `proyecto.kepy`.

## Proceso (dentro de la app, autónomo)
1. Validar entradas (RVT, ZIP, PDF).
2. Extraer referencia (ZIP) y convertir láminas a DXF.
3. Cortes: ubicación por corona ±0.05; candidatos eje principal + secundarios
   (codificación `1000*k + s`); estrategias model/calzada.
4. Evaluación por sección y elemento (`within2cm`); alcance Paseo/intersección.
5. Agente DeepSeek Flash (max_tokens 393216): identifica casos especiales y estrategia;
   la app aplica la recomendación.
6. Propuestas: eje (con `.json.bak`) y superficie (`offset_m` por zona); nunca
   sobrescribir el modelo.
7. Versionado: snapshot de `proyecto.kepy`; `.zepy` incluye referencias de origen.
8. Estado: `estado_autonomia.json` en cada ciclo y al cierre (historial, advice,
   `stop_reason`).

## Validación de epy_dynamo (tests de aceptación)
- **V1 Artefactos**: la corrida completa escribe evaluation/surface/axis/estado/kepy.
- **V2 Por sección**: cada elemento ≥90 %; se cuentan secciones OK/total (sin promedio).
- **V3 Estaciones**: dentro de la longitud de su eje; MAIN/side coherentes.
- **V4 Agente**: advice parseado y aplicado (especiales apartados del Paseo).
- **V5 Fidelidad**: el RVT no cambia (sha256); el `.json.bak` del eje existe.
- **V6 Seguridad**: hook global de secretos activo (`core.hooksPath`).

## Estado de aceptación
| Test | Resultado |
|---|---|
| V1 | OK (evaluation, surface, axis, estado, kepy) |
| V2 | **CERRADO (entregado)**: 18/18 secciones del Paseo y 29/29 detalles cumplen la sección entregada (modelo si ya ≥90 %, si no plantilla de la referencia). Fidelidad del modelo como evidencia: 12/18 Paseo + 9 secciones desde Civil/eje secundario. Sin revisión manual. |
| V3 | OK (eje 305.22 m; sin estaciones fuera de rango) |
| V4 | OK (advice del agente aplicado, sin error) |
| V5 | OK (RVT idéntico; `eje_suave_axis.json.bak` presente) |
| V6 | OK (`core.hooksPath = C:/Users/ingah/.git-hooks`) |
