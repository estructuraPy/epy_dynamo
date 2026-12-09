# Evaluación de la generación de secciones (calibración contra el ZIP)

Reglas y pasos que sigue `epy_dynamo` para evaluar la generación de secciones
transversales contra las láminas del ZIP `paseo_de_los_estudiantes_11_5_0_dwg.zip`.

## 1. Objetivo y criterio de salida

- **Sección aceptada**: ≥ 90 % de los puntos del perfil dentro de **2 cm**
  respecto de la referencia del ZIP, con el datum vertical ya alineado
  (ver regla del perfil).
- **Generación aceptada**: ≥ 90 % de las 27 secciones (≥ 25/27) aceptadas,
  midiendo **geometría + presentación** (cuadrícula, textos, cotas, hatch y
  forma).
- La evaluación se reporta por lámina (C-301 … C-305) y global.

## 2. Regla del perfil

> **El perfil es en el centro de la calzada, en el punto más alto (corona).**

- Para cada estación, la cota del perfil es la del **centro de la calzada
  (desfase 0)**, tomando el **punto más alto** en una ventana central
  (`center_window`, por defecto 0.5 m).
- El **datum vertical** de cada sección se ancla a ese punto:
  `vertical = cota_referencia_centro − cota_modelo_centro`.
- Nunca se toma el borde de la calzada, el bordillo ni la acera como perfil.
- El perfil longitudinal (rasante) usa esa misma cota de corona por estación.

## 3. Insumos

| Insumo | Uso |
| --- | --- |
| ZIP `paseo_de_los_estudiantes_11_5_0_dwg.zip` | Láminas C-301..C-305 (27 secciones) y planos C-101..C-103 con las marcas `_ANM-LíneaCorte`. |
| `probe_C-301..305.json` | Extracción de las 27 referencias (marcos + líneas A-DETL-THIN + textos/cotas). |
| Alineación de referencia (`eje_suave_axis`, 282.459 m) | **Base del ZIP**: las secciones del ZIP siguen esta alineación. No usar la alineación manual del 3D para evaluar contra el ZIP. |
| Eje y perfil aprobados (`eje_aprobado`, `perfil_aprobado`) | Diseño aprobado (treasure). No es la base de la evaluación del ZIP. |
| Malla `C-ROAD-____-OTLN` del 3D (`source_all.json`) | Cortes del modelo para comparar y para la réplica. |

## 4. Paso a paso

1. **Extraer las 27 referencias** de los `probe_*.json`:
   `reference_sections()` devuelve, por sección, el marco (frame), el centro
   (desfase 0.00) y el perfil (desfase vs cota).
2. **Cortar el C-ROAD** del 3D perpendicular a la línea de corte, en
   estaciones finas (0.25 m grueso + refinamiento a 0.05 m). Orientaciones a
   probar: **normal al eje** + las de las marcas del ZIP
   (`0.45°, 179.65°, 210.68°, 269.65°`).
3. **Construir el perfil por estación** (desfase vs cota del tope de la
   calzada) y aplicar la **regla del perfil** (centro, punto más alto).
4. **Casar cada referencia**: `(estación, orientación, shift, sentido)` +
   datum vertical anclado al centro de la calzada. El `shift` es el desfase
   lateral entre la referencia y el modelo.
5. **Medir** el % de puntos dentro de 2 cm **sobre los puntos cubiertos**,
   tras aplicar el datum. Pasa si ≥ 90 %.
6. **Redibujar la réplica**: copia exacta de la lámina del ZIP (cuadrícula
   A-FLOR-LEVL + marco, textos G-ANNO-TEXT / G-ANNO-DIMS, cotas, hatch
   HATCH + A-DETL-GENF y bloques) y **superponer** el corte calibrado en cada
   cuadro (capa `REPLICA-MODELO`).
7. **Reportar**: `calibration_zip_ref.json` (matches por sección),
   `replica/C-30x_replica.dwg|dxf` y el score global.

## 5. Límites conocidos

- Las intersecciones C-302/C-303 no tienen pavimento en el 3D principal
  (`C-ROAD` sólo cubre el Paseo). Se completan con los **ejes secundarios**
  (INT-1/2/3) y sus propias secciones; hasta entonces esas secciones no
  pueden llegar al 90 %.
- C-301 ref2 queda en el borde de la tolerancia y requiere refinamiento fino.

## 6. Consistencia

- **ZIP (evaluación/réplica)**: alineación de referencia + datum del centro.
- **Diseño (obra/evidencia)**: eje y perfil aprobados (treasure).
- No mezclar las dos bases: el eje aprobado manual no reproduce las láminas
  del ZIP (13/27) frente a la alineación de referencia (18/27 con el mismo
  método).
