"""Secciones homogeneas extremas ("casi puras"), epistemic_level="observed".

Para cada variable real se toma el 1 % y el 5 % de unidades mas extremas de Espana (por numero de
unidades con dato) y se suma su voto real observado en 2023 y 2026: % sobre validos, participacion y
variacion en puntos. Se usa la unidad comun 2023/2026/INE (cusec si existe, si no cumun).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from analysis.data import E23, E26, PARTIES, Context

EXTREMES = [
    ("renta_alta", "Renta mas alta", "renta_neta_media_persona", "high"),
    ("renta_baja", "Renta mas baja", "renta_neta_media_persona", "low"),
    ("envejecidas", "Mas envejecidas (65+)", "pct_65_plus", "high"),
    ("jovenes", "Mas jovenes (18-29)", "pct_18_29", "high"),
    ("pensiones", "Mayor % ingresos por pensiones", "pct_ingresos_pensiones", "high"),
    ("inmigracion", "Mayor % poblacion extranjera", "pct_extranjeros", "high"),
    ("universitarios", "Mayor % estudios superiores", "pct_estudios_superiores", "high"),
    ("paro", "Mayor paro registrado (municipal)", "tasa_paro_registrado", "high"),
    ("rurales", "Mas rurales (menor densidad)", "densidad_hab_km2", "low"),
    ("urbanas", "Mas urbanas (mayor densidad)", "densidad_hab_km2", "high"),
    ("renta_al_alza", "Mayor subida de renta en 5 anos", "delta_renta_5y_pct", "high"),
    ("renta_a_la_baja", "Peor evolucion de renta en 5 anos", "delta_renta_5y_pct", "low"),
    ("inmigracion_creciente", "Mayor aumento de extranjeros en 5 anos", "delta_extranjeros_5y_pp", "high"),
    ("alquiler", "Mayor % viviendas en alquiler", "pct_viviendas_alquiler", "high"),
    ("propietarios", "Mayor % viviendas en propiedad", "pct_viviendas_propiedad", "high"),
    ("unipersonales", "Mayor % hogares unipersonales", "pct_hogares_unipersonales", "high"),
    ("hogares_grandes", "Hogares mas grandes", "tamano_medio_hogar", "high"),
    ("autonomos", "Mayor % autonomos (municipal)", "pct_autonomos_reta", "high"),
    ("agrarias", "Mayor % afiliados agrarios (municipal)", "pct_afiliados_agrario", "high"),
]
TOPS = (1, 5)
RESULT_KEYS = PARTIES + ["SUMAR_PODEMOS", "OTROS", "PARTICIPACION"]


def common_frame(ctx: Context) -> dict | None:
    """Resultados de las elecciones disponibles + INE alineados en la unidad comun."""
    if "common_frame" in ctx._cache:
        return ctx._cache["common_frame"]
    elections = ctx.available_elections()
    info = ctx.detect(elections, need_socio=True) if elections else None
    out = None
    if info is not None:
        unit = info["unit"]
        wides = {e: ctx.wide(e, unit).loc[info["codes"]] for e in elections}
        out = {"info": info, "unit": unit, "elections": elections, "wides": wides,
               "socio": ctx.socio(unit).reindex(info["codes"])}
    ctx._cache["common_frame"] = out
    return out


def pooled_shares(w: pd.DataFrame) -> dict[str, float]:
    validos = w["validos"].sum()
    res = {p: (w[f"v_{p}"].sum() / validos if f"v_{p}" in w.columns else 0.0) for p in PARTIES}
    res["SUMAR_PODEMOS"] = res["SUMAR"] + res["PODEMOS"]
    res["OTROS"] = 1 - sum(res[p] for p in PARTIES)
    res["PARTICIPACION"] = w["votantes"].sum() / w["censo"].sum()
    return res


def run(ctx: Context) -> pd.DataFrame:
    cf = common_frame(ctx)
    if cf is None:
        ctx.warnings.append("Secciones extremas: sin unidad comun electoral + INE")
        return pd.DataFrame()
    e_last = cf["elections"][-1]
    rows = []
    for key, label, var, direction in EXTREMES:
        if var not in cf["socio"].columns:
            continue
        v = cf["socio"][var].dropna().astype(float)
        if len(v) < 100 or v.nunique() < 2:
            continue
        ordered = v.sort_values(ascending=(direction == "low"), kind="mergesort")
        for top in TOPS:
            k = max(1, int(np.ceil(len(ordered) * top / 100)))
            sel = ordered.index[:k]
            res = {e: pooled_shares(cf["wides"][e].loc[sel]) for e in cf["elections"]}
            base = {"key": key, "label": label, "variable": var, "direction": direction, "top_pct": top,
                    "unit": cf["unit"], "n_units": k, "n_units_total": len(ordered),
                    "censo": float(cf["wides"][e_last].loc[sel, "censo"].sum()),
                    "threshold": float(ordered.iloc[k - 1]), "var_mean": float(ordered.iloc[:k].mean()),
                    "var_national_median": float(v.median())}
            for p in RESULT_KEYS:
                p23 = res[E23][p] if E23 in res else np.nan
                p26 = res[E26][p] if E26 in res else np.nan
                rows.append({**base, "party": p, "pct_2023": p23, "pct_2026": p26,
                             "delta_pp": (p26 - p23) * 100})
    out = pd.DataFrame(rows)
    if len(out):
        out["epistemic_level"] = "observed"
    return out

