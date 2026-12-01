# Contrato de Datos y Arquitectura — Observatorio Electoral de España (23J 2023 y 29N 2026)

**Principios rectores:**
1. **100% DATOS REALES (0 encuestas, 0 CIS)**: todo análisis de comportamiento por grupos y transferencias 2023→2026 se construye exclusivamente sobre escrutinio real y datos administrativos del INE/SEPE/MIVAU mediante **cotas exactas de Duncan–Davis**, **inferencia ecológica RxC**, **secciones homogéneas extremas** y **modelos multivariables + SHAP**.
2. **Ejecución en GitHub Actions + Publicación en GitHub Releases y GitHub Pages**: el PC local solo guarda código fuente (< 2 MB). Toda descarga pesada, cómputo y generación de datos corre en runners Linux de GitHub Actions (`trading-optimizer-lab-org/observatorio-electoral-espana`).

## 1. Alcance
- **Convocatorias**: Elecciones Generales del **23 de julio de 2023** (`2023_07_23_GEN`) y del **29 de noviembre de 2026** (`2026_11_29_GEN`), Congreso y Senado.
- **Actualizable**: a 1/12/2026 los resultados del 29N son provisionales; el pipeline soporta re-ejecución incremental (`data_status: provisional | definitive`) y publicación automática en GitHub Releases y Pages.

## 2. Claves territoriales canónicas (SIEMPRE string con ceros a la izquierda)
- `ccaa_code`: 2 dígitos (ej. `"13"`)
- `prov_code`: 2 dígitos (ej. `"28"`)
- `cumun`: 5 dígitos (`prov_code + mun3`, ej. `"28079"`)
- `dist_code`: 7 dígitos (`cumun + dist2`, ej. `"2807901"`)
- `cusec`: 10 dígitos (`cumun + dist2 + sec3`, ej. `"2807901001"`)
- `mesa_code`: string (`cusec + letra_mesa`, ej. `"2807901001A"`)

## 3. Metadatos y niveles epistémicos obligatorios
- `election_id`: `"2023_07_23_GEN"` | `"2026_11_29_GEN"`
- `chamber`: `"congreso"` | `"senado"`
- `data_status`: `"definitive"` | `"provisional"`
- `vote_scope`: `"resident"` | `"cera"` | `"total"`
- `epistemic_level`: `"observed"` | `"bounds_exact"` | `"ecological_inferred"`
- `party_raw`: sigla oficial exacta.
- `party_family`: familia armonizada (`PP`, `PSOE`, `VOX`, `SUMAR`, `PODEMOS`, `ERC`, `JUNTS`, `EH_BILDU`, `PNV`, `BNG`, `CC`, `UPN`, `SALF`, `OTROS`, etc.).

## 4. Propiedad exclusiva de carpetas y contratos de salida

### Agente 1 — `src/ingest/electoral/` → `data/processed/electoral/`
- Descarga con fallback automático (resiliente a bloqueos de Azure/GitHub Actions):
  - 2023: SAGE Elections Parquet / Infoelectoral oficial / mirrors abiertos.
  - 2026 (29N): `resultados.29neleccionesgenerales.com` API/datos + Portal Electoral + Política Comparada + Infoelectoral (cuando publique ZIP definitivo).
- Salidas Parquet `zstd` nivel 9:
  - `results_seccion.parquet`: `election_id, chamber, data_status, vote_scope, ccaa_code, prov_code, cumun, dist_code, cusec, censo, votantes, validos, blancos, nulos, party_raw, party_family, votos`
  - `results_municipio.parquet`: mismas columnas agregadas a `cumun` (+ `mun_name`).
  - `results_provincia.parquet`: agregado a `prov_code` (+ `prov_name`, `ccaa_name`, `escanos_oficiales`, `cera_votos`).
  - `results_mesa.parquet`: (si disponible por mesa) con `mesa_code`.
  - `party_mapping.parquet`: `party_raw, party_family, party_name, color_hex`.
  - `manifest.json`: urls, fecha, estado, cobertura, filas, sha256, limitaciones.
- Entrypoint: `python -m ingest.electoral.run`

### Agente 2 — `src/ingest/socioeconomic/` → `data/processed/socioeconomic/`
- Descarga con fallback automático (INE API JSON / ADRH / Censo / mirrors GitHub si INE limita Azure):
  - `ine_renta_cusec.parquet`: `cusec, cumun, prov_code, year, renta_neta_media_persona, renta_neta_media_hogar, renta_mediana_uc, gini, p80_p20, pct_ingresos_pensiones, pct_ingresos_salarios, pct_ingresos_desempleo, tasa_pobreza_60`
  - `ine_demografia_cusec.parquet`: `cusec, cumun, prov_code, year, poblacion_total, edad_media, pct_18_29, pct_30_44, pct_45_64, pct_65_79, pct_80_plus, pct_65_plus, pct_mujeres, pct_extranjeros, pct_nacidos_extranjero, pct_estudios_superiores, pct_sin_estudios_primaria`
  - `empleo_vivienda_mun.parquet`: `cumun, prov_code, year, tasa_paro_registrado, parados_total, precio_alquiler_m2, precio_vivienda_m2`
  - `manifest.json`.
- Entrypoint: `python -m ingest.socioeconomic.run`

### Agente 3 — `src/ingest/geo/` + `src/simulator/` → `data/processed/geo/` + `web/site_data/geo/`
- Cartografía ligera simplificada (EPSG:4326) con fallback a mirrors GitHub (`spain-datasets` / INE):
  - `data/processed/geo/geo_features_cusec.parquet`: `cusec, cumun, prov_code, area_km2, lat, lon, tipo_entorno (urbano|intermedio|rural), dist_capital_km`
  - `web/site_data/geo/provincias.geojson` (< 1 MB) y `web/site_data/geo/municipios.geojson` (< 6 MB) listos para MapLibre/Leaflet en GitHub Pages.
  - `data/processed/geo/manifest.json`.
- Simulador electoral (`src/simulator/dhondt.py`):
  - Reproducción exacta Ley D'Hondt (350 escaños, barrera 3%, 52 circunscripciones, CERA).
  - Escaños marginales (*votos necesarios para cambiar el último escaño*), votos sin representación, índice Gallagher.
  - Sistemas alternativos: Sainte-Laguë, circunscripción única, barrera configurable, mayorías (176, 210 [3/5], 234 [2/3]) y Senado.
  - Exporta `web/site_data/simulator_base.json` con resultados oficiales 2023 y 2026 por circunscripción para simulación en vivo en el navegador.
- Entrypoints: `python -m ingest.geo.run` y `python -m simulator.run`

### Agente 4 — `src/analysis/` → `data/processed/analysis/` + `web/site_data/`
- **100 % datos reales (sin encuestas)**:
  1. `duncan_davis_bounds.parquet`: cotas matemáticas exactas `[min_pct, max_pct]` para cada grupo demográfico/renta y para transferencias 2023→2026 (`epistemic_level="bounds_exact"`).
  2. `ecological_profiles.parquet`: Inferencia Ecológica RxC sobre secciones censales para `P(partido | grupo)` y `P(grupo | partido)` con intervalos de confianza bootstrap (`epistemic_level="ecological_inferred"`).
  3. `vote_transfers_2023_2026.parquet`: Matriz de transferencias 2023→2026 (incluyendo abstención y variación de censo) con cotas exactas + estimación RxC + intervalos.
  4. `extreme_sections.parquet`: análisis de secciones homogéneas extremas (top 1% y 5% más ricas, pobres, envejecidas, jóvenes, pensionistas, inmigración, universitarios, rurales).
  5. `multivariable_shap.parquet`: modelos OLS/WLS + HistGradientBoosting + **SHAP** por partido controlando confusores.
  6. `build_site_data.py`: genera los JSON compactos en `web/site_data/` (`overview.json`, `profiles.json`, `transfers.json`, `extremes.json`, `shap.json`, `map_provincias.json`, `map_municipios.json`, `manifest.json`) para que GitHub Pages cargue al instante (< 15 MB total).
- Entrypoint: `python -m analysis.run`

### Agente 5 — `web/` (GitHub Pages Static App)
- Aplicación web estática en `web/` (`index.html`, `app.js`, `styles.css`, `simulator.js`) sin necesidad de build complejo (o Vite si aporta, preferible vanilla ES modules + Plotly.js CDN + MapLibre GL JS CDN para cero dependencias pesadas y despliegue instantáneo).
- Pestañas: Resumen 2023 vs 2026, Perfiles (Duncan–Davis + RxC + Secciones extremas), Transferencias 2023→2026 (Sankey), Mapa interactivo, Socioeconómico & SHAP, Simulador Congreso/Senado en vivo, Datos y Metodología (enlaces a Releases Parquet).

### Agente 6 — `.github/workflows/`
- `pipeline.yml`: ingesta paralela → análisis + simulador → publicación Parquet en GitHub Releases (`data-latest`) → deploy automático de `web/` a GitHub Pages.
- `ci.yml`: `pytest` + lint en cada push.

## 5. Regla de oro
- **Nunca inventar datos**: si una fuente oficial falla en Actions y no hay mirror válido, registrar el bloqueo en `manifest.json` y degradar con gracia (p. ej. nivel municipal si sección censal del 29N aún no está publicada) sin romper el resto del pipeline.
