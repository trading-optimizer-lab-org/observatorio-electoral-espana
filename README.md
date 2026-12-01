# Observatorio Electoral de España (23J 2023 y 29N 2026)

Análisis de las elecciones generales del 23 de julio de 2023 y del 29 de noviembre de 2026 hecho **solo con datos reales**: escrutinio oficial por sección censal y datos del INE, SEPE y MIVAU. **Sin encuestas y sin CIS.** Cada cifra indica si es observada, una cota exacta o una estimación ecológica.

- **Web:** https://trading-optimizer-lab-org.github.io/observatorio-electoral-espana/
- **Datos en Parquet:** [release `data-latest`](https://github.com/trading-optimizer-lab-org/observatorio-electoral-espana/releases/tag/data-latest). Se leen con Polars, DuckDB o pandas. Cada dominio trae su `manifest_*.json` con fuentes, fecha, cobertura y estado del dato (`provisional` o `definitive`). La cartografía va aparte: `provincias.geojson`, `municipios.geojson` y `web_geo_secciones.tar.gz`, con las secciones censales de cada provincia.

## Actualizar los datos del 29N en un clic

Los resultados del 29N siguen siendo provisionales. Para volver a cargarlos:

1. Entra en **Actions → Pipeline de datos y web → Run workflow**.
2. Deja las opciones como están y pulsa **Run workflow**.

El escrutinio electoral se descarga siempre de nuevo. Los datos socioeconómicos y la cartografía se reutilizan desde la release, porque no cambian. Así, la ejecución dura minutos, no horas. Al terminar se actualizan solos la release y la web.

- `force_refresh_all`: vuelve a descargar también los datos socioeconómicos, la cartografía y 2023.
- `skip_geo`: reutiliza la cartografía aunque se fuerce el resto.

Además, el pipeline se ejecuta solo **cada lunes a las 06:00 UTC** para recoger el escrutinio definitivo cuando lo publique el Ministerio del Interior.

## Los cuatro métodos

- **Cotas de Duncan-Davis.** Con los votos y la composición de cada sección, calcula el mínimo y el máximo matemáticamente posibles de, por ejemplo, el voto de los mayores de 65 a un partido. No supone nada: el dato real está siempre dentro del intervalo.
- **Inferencia ecológica RxC.** Cruza todas las secciones censales para estimar qué votó cada grupo, quién compone cada electorado y cómo pasó el voto de 2023 a 2026, abstención incluida. Da intervalos de confianza.
- **Secciones extremas.** Mira directamente las secciones donde un grupo es casi todo: el 1 % y el 5 % más ricas, más pobres, más envejecidas, más jóvenes o más rurales. Ahí el voto observado se acerca mucho al voto del grupo.
- **Modelos multivariables con SHAP.** Separa el peso de cada factor, como la renta, la edad, el paro o el entorno rural, controlando los demás, y muestra cuánto empuja cada uno el voto de cada partido.

## Cómo funciona

Todo el cálculo corre en GitHub Actions: tres ingestas en paralelo (electoral, socioeconómica y cartográfica), después el simulador y el análisis, los tests, la publicación de los Parquet en la release y el despliegue de la web en GitHub Pages. El repositorio solo guarda código. El contrato de datos está en [`docs/data_contract.md`](docs/data_contract.md).

Para desarrollo local:

```bash
uv sync
uv run pytest -q
```
