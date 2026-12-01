"""Pipeline socioeconómico: INE (ADRH + Censo anual), SEPE y MIVAU -> Parquet zstd 9 + manifest.json.

Uso: python -m ingest.socioeconomic.run --output-dir data/processed/socioeconomic
Los ficheros crudos se guardan en un directorio temporal que se borra al terminar.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import logging
import shutil
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

from . import builders as b
from . import sources as s
from .parsing import check_ine_csv

log = logging.getLogger("ingest.socioeconomic")

RENTA_KINDS = ["adrh_renta", "adrh_fuente", "adrh_gini", "adrh_umbral_relativo"]
CENSO_KINDS = ["censo_edad", "censo_nacionalidad", "censo_nacimiento", "censo_estudios", "adrh_demograficos"]

LIMITATIONS = [
    "pct_18_29: el Censo anual por sección solo publica grupos quinquenales; se suma 2/5 del "
    "grupo 15-19 (reparto uniforme por año de edad) a 20-29. Resto de tramos de edad exactos.",
    "edad_media: calculada con las marcas de clase de los grupos quinquenales (100+ = 102,5).",
    "pct_sin_estudios_primaria: categoría oficial 'Educación primaria e inferior' sobre "
    "población de 15 y más años (la tabla agrupada no separa 'sin estudios'). "
    "pct_estudios_superiores: 'Educación superior' sobre población de 15 y más años.",
    "pct_ingresos_*: 'Distribución por fuente de ingresos' del ADRH (porcentaje de la renta "
    "bruta por fuente). tasa_pobreza_60: población con renta por unidad de consumo por debajo "
    "del 60% de la mediana (umbral relativo, sexo total).",
    "Las secciones censales cambian cada año: se publica cada año con su propio seccionado "
    "(ADRH año N y Censo a 1 de enero del año N).",
    "parados_total: media anual del paro registrado (SEPE) con los meses publicados; los valores "
    "'<5' son secreto estadístico y se excluyen de la media. tasa_paro_registrado = parados / "
    "población de 15 a 64 años del Censo anual del mismo año x 100 (no es la tasa de paro EPA).",
    "precio_alquiler_m2: SERPAVI (MIVAU), mediana de renta €/m² mes de vivienda colectiva "
    "(columna ALQM2_LV_M_VC_AA); solo municipios con 10 o más alquileres declarados.",
    "precio_vivienda_m2: siempre null por decisión del proyecto (2026-12-01). La única fuente "
    "oficial municipal (MIVAU valor tasado, tabla 35103500) es un .XLS antiguo sin códigos INE.",
    "delta_renta_5y_pct: variación % de renta_neta_media_persona frente al mismo cusec 5 años "
    "antes (p. ej. 2019->2024). delta_extranjeros_5y_pp: diferencia en puntos de pct_extranjeros "
    "frente al mismo cusec 5 años antes (2021->2026). Si el INE renumera o redibuja una sección, "
    "el mismo código puede no cubrir el mismo territorio; sin dato base queda null.",
    "pct_viviendas_alquiler / pct_viviendas_propiedad: Censo de Población y Viviendas 2021 "
    "(C2021_Indicadores.csv, t20_2 y t20_1 sobre viviendas principales t19_1). Solo existe para "
    "year=2021 con el seccionado de 1-1-2021; no se copia a otros años. Las secciones pequeñas "
    "vienen en blanco por secreto estadístico y quedan null.",
    "tamano_medio_hogar / pct_hogares_unipersonales: ADRH 'Indicadores demográficos' por sección "
    "(años 2021-2024 en esta tabla; 2025 y 2026 aún no publicados).",
    "afiliados_total / pct_autonomos_reta / pct_afiliados_agrario: Seguridad Social, 'Total "
    "afiliados por régimen' por municipio, último día del último mes publicado (ver "
    "afiliacion_periodo), en la fila del año de ese mes. Afiliados por municipio de la cuenta "
    "de cotización o del autónomo, no de residencia. Cuando una casilla es '<5' el total se "
    "publica como '>=N' y no es exacto: entonces quedan null. pct_* = régimen / total.",
]


def _download_group(http: httpx.Client, ids: dict[str, list[int]], kinds: list[str], raw: Path,
                    srclog: s.SourceLog, workers: int) -> tuple[dict[str, list[Path]], dict[str, list[int]]]:
    jobs = [(k, t) for k in kinds for t in ids[k]]

    def fetch(job):
        kind, tid = job
        dest = raw / f"{kind}_{tid}.csv"
        urls = s.ine_table_urls(tid)
        ok = s.download(http, urls, dest, srclog, label=f"ine_{kind}", validate=check_ine_csv)
        if not ok:
            log.warning("Tabla INE %s (%s) descartada: %s", tid, kind, srclog.last_error(urls[0]))
        return kind, tid, dest if ok else None

    paths: dict[str, list[Path]] = {k: [] for k in kinds}
    failed: dict[str, list[int]] = {k: [] for k in kinds}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for kind, tid, dest in pool.map(fetch, jobs):
            (paths[kind].append(dest) if dest else failed[kind].append(tid))
    for k in kinds:
        log.info("%s: %d tablas OK, %d fallidas", k, len(paths[k]), len(failed[k]))
    return paths, failed


def _record_errors(manifest: dict, failed: dict[str, list[int]], srclog: s.SourceLog) -> None:
    """Motivo de cada tabla descartada (HTTP, HTML con 200 o cabeceras exactas si viene malformada)."""
    for tids in failed.values():
        for tid in tids:
            manifest["failed_table_errors"][str(tid)] = srclog.last_error(s.ine_table_urls(tid)[0])


def _cleanup(paths: dict[str, list[Path]]) -> None:
    for ps in paths.values():
        for p in ps:
            p.unlink(missing_ok=True)


def _write(rows: list[dict], columns: list[str], path: Path) -> dict:
    import polars as pl

    int_cols = {"year": pl.Int32, "poblacion_total": pl.Int64, "afiliados_total": pl.Int64}
    str_cols = {"cusec", "cumun", "prov_code"}
    schema = {c: (pl.Utf8 if c in str_cols else int_cols.get(c, pl.Float64)) for c in columns}
    df = pl.DataFrame(rows, schema=schema, orient="row") if rows else pl.DataFrame(schema=schema)
    df = df.select(columns)
    df.write_parquet(path, compression="zstd", compression_level=9)
    data = path.read_bytes()
    years = sorted(df["year"].unique().drop_nulls().to_list()) if df.height else []
    info = {
        "file": path.name,
        "rows": df.height,
        "size_mb": round(len(data) / 1e6, 3),
        "sha256": hashlib.sha256(data).hexdigest(),
        "years": years,
        "non_null_share": {c: round(1 - df[c].null_count() / df.height, 4) if df.height else 0.0
                           for c in columns},
        "out_of_range_pct": b.out_of_range(rows),
    }
    for key in ("cusec", "cumun"):
        if key in df.columns and df.height:
            info[f"n_{key}_by_year"] = {
                str(r["year"]): r["n"]
                for r in df.group_by("year").agg(pl.col(key).n_unique().alias("n")).sort("year").to_dicts()
            }
            break
    return info


def run(output_dir: Path, workers: int, sepe_start: int) -> dict:
    output_dir.mkdir(parents=True, exist_ok=True)
    raw = Path(tempfile.mkdtemp(prefix="socioeco_raw_"))
    srclog = s.SourceLog()
    manifest: dict = {
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "pipeline": "ingest.socioeconomic",
        "outputs": {},
        "failed_tables": {},
        "failed_table_errors": {},
        "limitations": LIMITATIONS,
    }
    try:
        with s.client() as http:
            ids = s.discover_table_ids(http, srclog)
            manifest["ine_tables"] = {k: {"operation": s.TABLE_SPECS[k][0], "name": s.TABLE_SPECS[k][2],
                                          "ids": v} for k, v in ids.items()}

            paths, failed = _download_group(http, ids, RENTA_KINDS, raw, srclog, workers)
            manifest["failed_tables"].update({k: v for k, v in failed.items() if v})
            _record_errors(manifest, failed, srclog)
            renta = b.build_renta(paths)
            _cleanup(paths)
            manifest["outputs"]["ine_renta_cusec"] = _write(
                renta, b.RENTA_COLUMNS, output_dir / "ine_renta_cusec.parquet")
            del renta

            paths, failed = _download_group(http, ids, CENSO_KINDS, raw, srclog, workers)
            manifest["failed_tables"].update({k: v for k, v in failed.items() if v})
            _record_errors(manifest, failed, srclog)
            c21 = raw / "C2021_Indicadores.csv"
            if s.download(http, s.CENSO2021_INDICADORES_URLS, c21, srclog, label="ine_censo2021_indicadores"):
                paths["censo2021_indicadores"] = [c21]
            else:
                manifest["failed_tables"]["censo2021_indicadores"] = s.CENSO2021_INDICADORES_URLS
            demo, pob_1564 = b.build_demografia(paths)
            _cleanup(paths)
            manifest["outputs"]["ine_demografia_cusec"] = _write(
                demo, b.DEMO_COLUMNS, output_dir / "ine_demografia_cusec.parquet")
            del demo

            paro, months = _sepe(http, raw, srclog, sepe_start)
            manifest["sepe_months_by_year"] = {str(y): m for y, m in months.items()}
            alquiler = _serpavi(http, raw, srclog)
            afiliacion, periodo = _afiliacion(http, raw, srclog)
            manifest["afiliacion_periodo"] = periodo
            emp = b.build_empleo_vivienda(paro, pob_1564, alquiler, afiliacion)
            manifest["outputs"]["empleo_vivienda_mun"] = _write(
                emp, b.EMPLEO_COLUMNS, output_dir / "empleo_vivienda_mun.parquet")
    finally:
        shutil.rmtree(raw, ignore_errors=True)
    manifest["sources"] = srclog.entries
    (output_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2),
                                              encoding="utf-8")
    return manifest


def _sepe(http: httpx.Client, raw: Path, srclog: s.SourceLog, start: int):
    paths = []
    for year in range(start, dt.date.today().year + 1):
        dest = raw / f"sepe_{year}.csv"
        if s.download(http, [s.SEPE_URL.format(year=year)], dest, srclog, label="sepe_paro_municipios"):
            paths.append(dest)
    paro, months = b.build_paro(paths)
    for p in paths:
        p.unlink(missing_ok=True)
    return paro, months


def _afiliacion(http: httpx.Client, raw: Path, srclog: s.SourceLog) -> tuple[dict, str | None]:
    """Último mes de afiliación por municipio. Si falla, columnas null y queda en el manifest."""
    dest = raw / "afiliacion_municipios.xlsx"
    if not s.download(http, s.ss_afiliacion_urls(http, srclog), dest, srclog, label="ss_afiliacion_municipios"):
        return {}, None
    try:
        period, data = b.read_afiliacion_municipios(dest)
    except (KeyError, ValueError, OSError, StopIteration) as e:
        srclog.add(kind="ss_afiliacion_parse", ok=False, error=str(e)[:200])
        return {}, None
    finally:
        dest.unlink(missing_ok=True)
    if period is None:
        srclog.add(kind="ss_afiliacion_parse", ok=False, error="no se encontró 'FECHA DE DATOS'")
        return {}, None
    year, month = period
    return {(cumun, year): v for cumun, v in data.items()}, f"{year}-{month:02d}"


def _serpavi(http: httpx.Client, raw: Path, srclog: s.SourceLog) -> dict:
    dest = raw / "serpavi.xlsx"
    if not s.download(http, [s.serpavi_url(http, srclog), s.SERPAVI_FALLBACK_URL], dest, srclog,
                      label="mivau_serpavi"):
        return {}
    try:
        return b.read_serpavi_municipios(dest)
    except (KeyError, ValueError, OSError) as e:
        srclog.add(kind="mivau_serpavi_parse", ok=False, error=str(e)[:200])
        return {}
    finally:
        dest.unlink(missing_ok=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--output-dir", type=Path, default=Path("data/processed/socioeconomic"))
    ap.add_argument("--workers", type=int, default=8, help="descargas en paralelo")
    ap.add_argument("--sepe-start-year", type=int, default=b.MIN_YEAR_MUNICIPAL)
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    m = run(args.output_dir, args.workers, args.sepe_start_year)
    for name, info in m["outputs"].items():
        log.info("%s: %d filas, %.2f MB, años %s", name, info["rows"], info["size_mb"], info["years"])
    if m["failed_tables"]:
        log.warning("Tablas INE fallidas: %s", m["failed_tables"])


if __name__ == "__main__":
    main()
