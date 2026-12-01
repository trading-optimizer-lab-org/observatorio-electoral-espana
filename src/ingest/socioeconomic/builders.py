"""Convierte las tablas oficiales descargadas en filas con el esquema del contrato de datos.

Todo es Python puro salvo la lectura de los Excel de SERPAVI y de afiliación a la
Seguridad Social (openpyxl, import perezoso).
"""

from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path

from .parsing import (
    age_group,
    extract_cumun,
    extract_cusec,
    iter_censo2021_indicadores,
    iter_ine_csv,
    iter_sepe_csv,
    norm_text,
    parse_es_number,
    pct,
)

RENTA_COLUMNS = [
    "cusec", "cumun", "prov_code", "year",
    "renta_neta_media_persona", "renta_neta_media_hogar", "renta_mediana_uc",
    "gini", "p80_p20",
    "pct_ingresos_pensiones", "pct_ingresos_salarios", "pct_ingresos_desempleo",
    "tasa_pobreza_60", "delta_renta_5y_pct",
]
DEMO_COLUMNS = [
    "cusec", "cumun", "prov_code", "year", "poblacion_total", "edad_media",
    "pct_18_29", "pct_30_44", "pct_45_64", "pct_65_79", "pct_80_plus", "pct_65_plus",
    "pct_mujeres", "pct_extranjeros", "pct_nacidos_extranjero",
    "pct_estudios_superiores", "pct_sin_estudios_primaria",
    "delta_extranjeros_5y_pp",
    "pct_viviendas_alquiler", "pct_viviendas_propiedad",
    "tamano_medio_hogar", "pct_hogares_unipersonales",
]
EMPLEO_COLUMNS = [
    "cumun", "prov_code", "year", "tasa_paro_registrado", "parados_total",
    "precio_alquiler_m2", "precio_vivienda_m2",
    "afiliados_total", "pct_autonomos_reta", "pct_afiliados_agrario",
]
PCT_COLUMNS = [c for c in RENTA_COLUMNS + DEMO_COLUMNS + EMPLEO_COLUMNS
               if c.startswith("pct_") or c in ("tasa_pobreza_60", "tasa_paro_registrado")]

# Primer año con denominador censal por sección (Censo anual del INE empieza en 2021).
MIN_YEAR_MUNICIPAL = 2021
# Año de referencia del Censo de Población y Viviendas 2021 (1 de enero de 2021).
CENSO_2021_YEAR = 2021
DELTA_YEARS = 5
_MONTHS = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
           "septiembre", "octubre", "noviembre", "diciembre"]
_PERIOD_RE = re.compile(r"(" + "|".join(_MONTHS) + r")\s+de\s+(\d{4})")


def add_delta(rows: list[dict], key: str, src: str, dst: str, relative: bool) -> list[dict]:
    """Variación de `src` respecto al mismo `key` (cusec o cumun) cinco años antes.

    relative=True: variación en %; False: diferencia en puntos. Sin dato base -> None.
    """
    index = {(r[key], r["year"]): r.get(src) for r in rows}
    out = []
    for r in rows:
        cur, base = r.get(src), index.get((r[key], r["year"] - DELTA_YEARS))
        if cur is None or base is None or (relative and base <= 0):
            delta = None
        else:
            delta = 100.0 * (cur / base - 1.0) if relative else cur - base
        out.append({**r, dst: delta})
    return out


# ---------------------------------------------------------------- ADRH (renta)

def _renta_var(kind: str, dim: str, sexo: str) -> str | None:
    if kind == "adrh_renta":
        return {
            "renta neta media por persona": "renta_neta_media_persona",
            "renta neta media por hogar": "renta_neta_media_hogar",
            "mediana de la renta por unidad de consumo": "renta_mediana_uc",
        }.get(dim)
    if kind == "adrh_fuente":
        return {
            "fuente de ingreso: salario": "pct_ingresos_salarios",
            "fuente de ingreso: pensiones": "pct_ingresos_pensiones",
            "fuente de ingreso: prestaciones por desempleo": "pct_ingresos_desempleo",
        }.get(dim)
    if kind == "adrh_gini":
        if dim.startswith("indice de gini"):
            return "gini"
        if "p80/p20" in dim:
            return "p80_p20"
        return None
    if kind == "adrh_umbral_relativo":
        if sexo in ("", "total") and "debajo" in dim and "60%" in dim:
            return "tasa_pobreza_60"
    return None


def build_renta(paths_by_kind: dict[str, list[Path]]) -> list[dict]:
    """Filas de ine_renta_cusec. Si una sección aparece en dos tablas, gana el primer valor no nulo."""
    acc: dict[tuple[str, int], dict] = defaultdict(dict)
    for kind, paths in paths_by_kind.items():
        for path in paths:
            for r in iter_ine_csv(path):
                cusec = extract_cusec(r["seccion"])
                if cusec is None or r["year"] is None or r["value"] is None:
                    continue
                var = _renta_var(kind, r["dims"][0] if r["dims"] else "", r["sexo"])
                if var is not None:
                    acc[(cusec, r["year"])].setdefault(var, r["value"])
    rows = [_with_keys(cusec, year, vals, RENTA_COLUMNS) for (cusec, year), vals in sorted(acc.items())]
    return add_delta(rows, "cusec", "renta_neta_media_persona", "delta_renta_5y_pct", relative=True)


def _with_keys(cusec: str, year: int, vals: dict, columns: list[str]) -> dict:
    row = {c: vals.get(c) for c in columns}
    row.update(cusec=cusec, cumun=cusec[:5], prov_code=cusec[:2], year=year)
    return row


# ------------------------------------------------------- Censo anual (demografía)

def _edad_stats(groups: dict[int, tuple[int | None, float | None]], total: float | None,
                mujeres: float | None) -> dict:
    def s(lo: int, hi: int | None) -> float | None:
        vals = [n for a, (_, n) in groups.items() if a >= lo and (hi is None or a <= hi)]
        return None if not vals or any(v is None for v in vals) else sum(vals)

    g15 = groups.get(15, (None, None))[1]
    g20_29 = s(20, 29)
    # 18-29: el Censo por sección solo publica grupos quinquenales. Se toma 2/5 del grupo 15-19
    # (reparto uniforme por año de edad). Documentado en manifest.json como aproximación.
    p18_29 = None if g15 is None or g20_29 is None else 0.4 * g15 + g20_29
    complete = groups and all(n is not None for _, n in groups.values())
    edad_media = None
    if complete and total:
        weighted = sum((a + ((hi - a + 1) / 2 if hi is not None else 2.5)) * n
                       for a, (hi, n) in groups.items())
        den = sum(n for _, n in groups.values())
        edad_media = weighted / den if den > 0 else None
    return {
        "poblacion_total": None if total is None else int(round(total)),
        "edad_media": edad_media,
        "pct_18_29": pct(p18_29, total),
        "pct_30_44": pct(s(30, 44), total),
        "pct_45_64": pct(s(45, 64), total),
        "pct_65_79": pct(s(65, 79), total),
        "pct_80_plus": pct(s(80, None), total),
        "pct_65_plus": pct(s(65, None), total),
        "pct_mujeres": pct(mujeres, total),
    }


def _collect_edad(paths: list[Path]):
    """Devuelve (por sección, por municipio) con grupos de edad, total y mujeres."""
    sec: dict[tuple[str, int], dict] = defaultdict(lambda: {"groups": {}, "total": None, "mujeres": None})
    mun_groups: dict[tuple[str, int, int], float] = {}
    for path in paths:
        for r in iter_ine_csv(path):
            if r["year"] is None:
                continue
            label = r["dims"][0] if r["dims"] else ""
            ag = age_group(label)
            cusec = extract_cusec(r["seccion"])
            if cusec is None:
                cumun = extract_cumun(r["municipio"]) if not r["seccion"] else None
                if cumun and r["sexo"] == "total" and ag and 15 <= ag[0] <= 60 and r["value"] is not None:
                    mun_groups.setdefault((cumun, r["year"], ag[0]), r["value"])
                continue
            d = sec[(cusec, r["year"])]
            if ag is None:
                if r["sexo"] == "total":
                    d["total"] = d["total"] if d["total"] is not None else r["value"]
                elif r["sexo"] == "mujeres":
                    d["mujeres"] = d["mujeres"] if d["mujeres"] is not None else r["value"]
            elif r["sexo"] == "total":
                d["groups"].setdefault(ag[0], (ag[1], r["value"]))
    mun_1564: dict[tuple[str, int], float] = defaultdict(float)
    for (cumun, year, _), n in mun_groups.items():
        mun_1564[(cumun, year)] += n
    return sec, dict(mun_1564)


def _collect_share(paths: list[Path], num_label: str, den_label: str = "total") -> dict:
    """Para tablas 'Total / categoría' por sección: devuelve {(cusec, year): (num, den)}."""
    out: dict[tuple[str, int], list] = defaultdict(lambda: [None, None])
    for path in paths:
        for r in iter_ine_csv(path):
            cusec = extract_cusec(r["seccion"])
            if cusec is None or r["year"] is None or r["sexo"] not in ("", "total"):
                continue
            label = r["dims"][0] if r["dims"] else ""
            slot = 0 if label == num_label else 1 if label == den_label else None
            if slot is not None and out[(cusec, r["year"])][slot] is None:
                out[(cusec, r["year"])][slot] = r["value"]
    return out


def _collect_hogares_adrh(paths: list[Path]) -> dict[tuple[str, int], dict]:
    """ADRH 'Indicadores demográficos': tamaño medio del hogar y % de hogares unipersonales."""
    names = {"tamano medio del hogar": "tamano_medio_hogar",
             "porcentaje de hogares unipersonales": "pct_hogares_unipersonales"}
    out: dict[tuple[str, int], dict] = defaultdict(dict)
    for path in paths:
        for r in iter_ine_csv(path):
            cusec = extract_cusec(r["seccion"])
            var = names.get(r["dims"][0]) if r["dims"] else None
            if cusec and var and r["year"] is not None and r["value"] is not None:
                out[(cusec, r["year"])].setdefault(var, r["value"])
    return out


def collect_tenencia_2021(paths: list[Path]) -> dict[tuple[str, int], dict]:
    """Censo 2021 por sección: % de viviendas principales en alquiler y en propiedad."""
    out: dict[tuple[str, int], dict] = {}
    for path in paths:
        for r in iter_censo2021_indicadores(path):
            den = r["t19_1"]
            if den is None and None not in (r["t20_1"], r["t20_2"], r["t20_3"]):
                den = r["t20_1"] + r["t20_2"] + r["t20_3"]
            out.setdefault((r["cusec"], CENSO_2021_YEAR), {
                "pct_viviendas_alquiler": pct(r["t20_2"], den),
                "pct_viviendas_propiedad": pct(r["t20_1"], den),
            })
    return out


def build_demografia(paths_by_kind: dict[str, list[Path]]) -> tuple[list[dict], dict]:
    """Filas de ine_demografia_cusec y población municipal de 15 a 64 años {(cumun, year): n}."""
    sec, mun_1564 = _collect_edad(paths_by_kind.get("censo_edad", []))
    shares = {
        "pct_extranjeros": _collect_share(paths_by_kind.get("censo_nacionalidad", []), "extranjera"),
        "pct_nacidos_extranjero": _collect_share(paths_by_kind.get("censo_nacimiento", []), "extranjero"),
    }
    estudios = paths_by_kind.get("censo_estudios", [])
    shares["pct_estudios_superiores"] = _collect_share(estudios, "educacion superior")
    shares["pct_sin_estudios_primaria"] = _collect_share(estudios, "educacion primaria e inferior")

    hogares = _collect_hogares_adrh(paths_by_kind.get("adrh_demograficos", []))
    tenencia = collect_tenencia_2021(paths_by_kind.get("censo2021_indicadores", []))

    keys = set(sec)
    for sh in shares.values():
        keys |= set(sh)
    # Hogares (ADRH) y tenencia (Censo 2021) solo se añaden en años del Censo anual.
    keys |= {k for k in set(hogares) | set(tenencia) if k[1] >= MIN_YEAR_MUNICIPAL}
    rows = []
    for cusec, year in sorted(keys):
        d = sec.get((cusec, year))
        vals = _edad_stats(d["groups"], d["total"], d["mujeres"]) if d else {}
        for col, sh in shares.items():
            num, den = sh.get((cusec, year), (None, None))
            vals[col] = pct(num, den)
        vals.update(hogares.get((cusec, year), {}))
        vals.update(tenencia.get((cusec, year), {}))
        rows.append(_with_keys(cusec, year, vals, DEMO_COLUMNS))
    rows = add_delta(rows, "cusec", "pct_extranjeros", "delta_extranjeros_5y_pp", relative=False)
    return rows, mun_1564


# ------------------------------------------------------- Empleo y vivienda

def build_paro(paths: list[Path]) -> tuple[dict, dict]:
    """Media anual del paro registrado por municipio y meses usados por año."""
    sums: dict[tuple[str, int], list[float]] = defaultdict(list)
    months: dict[int, set] = defaultdict(set)
    for path in paths:
        for r in iter_sepe_csv(path):
            year = int(r["month"][:4])
            months[year].add(r["month"])
            if r["parados"] is not None:
                sums[(r["cumun"], year)].append(r["parados"])
    mean = {k: sum(v) / len(v) for k, v in sums.items() if v}
    return mean, {y: sorted(m) for y, m in months.items()}


_SERPAVI_COL = re.compile(r"^ALQM2_LV_M_VC_(\d{2})$")


def read_serpavi_municipios(path: Path) -> dict[tuple[str, int], float]:
    """Mediana de la renta de alquiler €/m² mes, vivienda colectiva (columnas ALQM2_LV_M_VC_AA)."""
    from openpyxl import load_workbook

    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        ws = wb["Municipios"]
        rows = ws.iter_rows(values_only=True)
        header = [str(h).strip() if h is not None else "" for h in next(rows)]
        i_mun = header.index("CUMUN")
        cols = {i: 2000 + int(m.group(1)) for i, h in enumerate(header) if (m := _SERPAVI_COL.match(h))}
        out: dict[tuple[str, int], float] = {}
        for row in rows:
            raw = row[i_mun] if i_mun < len(row) else None
            if raw is None:
                continue
            cumun = str(raw).split(".")[0].strip().zfill(5)
            if not (cumun.isdigit() and len(cumun) == 5):
                continue
            for i, year in cols.items():
                v = row[i] if i < len(row) else None
                try:
                    fv = float(v) if v not in (None, "") else None
                except (TypeError, ValueError):
                    fv = None
                if fv is not None:
                    out[(cumun, year)] = fv
        return out
    finally:
        wb.close()


def afiliacion_from_rows(rows) -> tuple[tuple[int, int] | None, dict[str, dict]]:
    """Excel 'Total Afiliados por Régimen' de la Seguridad Social (último día del mes).

    Verificado el 2026-12-01 (AfiliadosMuni-10-2026.xlsx): fila 1 'FECHA DE DATOS: OCTUBRE DE
    2026'; cabecera PROVINCIA | MUNICIPIO | TRAB | Reg. General(1) | R. G.- S.E.Agrario |
    R. G.- S.E.Hogar | R. E. MAR | R. E. T. Autónomos | R. E. M. Carbón | TOTAL.
    Las casillas con menos de 5 afiliados salen '<5' y entonces el TOTAL sale '>=N':
    esos valores quedan en None (no son exactos).
    Devuelve ((año, mes), {cumun: {'total', 'reta', 'agrario'}}).
    """
    period, idx, out = None, None, {}
    for row in rows:
        cells = ["" if c is None else str(c) for c in row]
        names = [norm_text(c) for c in cells]
        if period is None and names and "fecha de datos" in names[0]:
            m = _PERIOD_RE.search(names[0])
            if m:
                period = (int(m.group(2)), _MONTHS.index(m.group(1)) + 1)
            continue
        if idx is None:
            if "municipio" in names and "total" in names:
                idx = {
                    "mun": names.index("municipio"),
                    "total": names.index("total"),
                    "reta": next(i for i, n in enumerate(names) if "autonomos" in n),
                    "agrario": next(i for i, n in enumerate(names) if "agrario" in n),
                }
            continue
        if len(cells) <= max(idx.values()):
            continue
        cumun = extract_cumun(cells[idx["mun"]])
        if cumun:
            out[cumun] = {k: parse_es_number(cells[idx[k]]) for k in ("total", "reta", "agrario")}
    return period, out


def read_afiliacion_municipios(path: Path) -> tuple[tuple[int, int] | None, dict[str, dict]]:
    from openpyxl import load_workbook

    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        return afiliacion_from_rows(wb.worksheets[0].iter_rows(values_only=True))
    finally:
        wb.close()


def build_empleo_vivienda(paro: dict, pob_1564: dict, alquiler: dict,
                          afiliacion: dict | None = None) -> list[dict]:
    """afiliacion: {(cumun, year): {'total', 'reta', 'agrario'}} del último mes publicado."""
    afiliacion = afiliacion or {}
    keys = {k for k in set(paro) | set(alquiler) | set(afiliacion) if k[1] >= MIN_YEAR_MUNICIPAL}
    rows = []
    for cumun, year in sorted(keys):
        parados = paro.get((cumun, year))
        af = afiliacion.get((cumun, year), {})
        total = af.get("total")
        rows.append({
            "cumun": cumun,
            "prov_code": cumun[:2],
            "year": year,
            "tasa_paro_registrado": pct(parados, pob_1564.get((cumun, year))),
            "parados_total": parados,
            "precio_alquiler_m2": alquiler.get((cumun, year)),
            # Valor tasado MIVAU (tabla 35103500) no integrado: ver manifest.json.
            "precio_vivienda_m2": None,
            "afiliados_total": None if total is None else int(total),
            "pct_autonomos_reta": pct(af.get("reta"), total),
            "pct_afiliados_agrario": pct(af.get("agrario"), total),
        })
    return rows


def out_of_range(rows: list[dict]) -> dict[str, int]:
    """Cuenta porcentajes fuera de [0, 100] para dejarlo registrado en el manifest."""
    bad: dict[str, int] = defaultdict(int)
    for r in rows:
        for c in PCT_COLUMNS:
            v = r.get(c)
            if v is not None and not (0.0 <= v <= 100.0):
                bad[c] += 1
    return dict(bad)
