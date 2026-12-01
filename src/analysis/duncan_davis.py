"""Cotas exactas de Duncan-Davis (epistemic_level="bounds_exact").

Para una unidad i con proporcion de grupo X_i y proporcion de la columna (partido/abstencion) T_i:
    L_i = max(0, (T_i - (1 - X_i)) / X_i)      U_i = min(1, T_i / X_i)
Agregado (nacional o CCAA) ponderando por el tamano del grupo N_i X_i:
    [sum w_i L_i, sum w_i U_i] con w_i = N_i X_i / sum N_i X_i
Las cotas son el rango exacto compatible con los margenes observados: cualquier matriz individual
no negativa con esos margenes cae dentro, por eso contienen siempre el valor verdadero.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from analysis.data import CATEGORIES, E23, E26, Context, category_counts, weighted_quantile_bins

TRANSFER_ID = f"{E23}->{E26}"

# Grupos composicionales: proporcion del grupo dentro del electorado de la unidad.
AGE_COLS = {"pct_18_29": "18-29", "pct_30_44": "30-44", "pct_45_64": "45-64", "pct_65_plus": "65+"}
# Variables de contexto (atributo de la unidad, no proporcion de personas): grupos = deciles de electorado.
CONTEXTUAL = {
    "renta_decil": ("renta_neta_media_persona", "Renta neta media por persona"),
    "pensiones_decil": ("pct_ingresos_pensiones", "% de ingresos por pensiones"),
    "extranjeros_decil": ("pct_extranjeros", "% de poblacion extranjera"),
    "estudios_decil": ("pct_estudios_superiores", "% con estudios superiores"),
    "paro_decil": ("tasa_paro_registrado", "Tasa de paro registrado (municipal)"),
    "densidad_decil": ("densidad_hab_km2", "Densidad de poblacion"),
    "delta_renta_decil": ("delta_renta_5y_pct", "Variacion de la renta en 5 anos (%)"),
    "delta_extranjeros_decil": ("delta_extranjeros_5y_pp", "Variacion de extranjeros en 5 anos (pp)"),
    "alquiler_decil": ("pct_viviendas_alquiler", "% viviendas en alquiler"),
    "unipersonales_decil": ("pct_hogares_unipersonales", "% hogares unipersonales"),
    "tamano_hogar_decil": ("tamano_medio_hogar", "Tamano medio del hogar"),
    "autonomos_decil": ("pct_autonomos_reta", "% afiliados autonomos (municipal)"),
    "agrario_decil": ("pct_afiliados_agrario", "% afiliados al regimen agrario (municipal)"),
}


def local_bounds(x: np.ndarray, t: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Cotas locales de P(columna | grupo). NaN donde x == 0 (grupo ausente)."""
    x = np.asarray(x, dtype=float)
    t = np.asarray(t, dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        lo = np.maximum(0.0, (t - (1.0 - x)) / x)
        hi = np.minimum(1.0, t / x)
    bad = ~(x > 0)
    lo = np.where(bad, np.nan, np.minimum(lo, 1.0))
    hi = np.where(bad, np.nan, np.maximum(hi, 0.0))
    return lo, hi


def aggregate_arrays(N: np.ndarray, X: np.ndarray, T: np.ndarray) -> dict:
    """Votos minimos/maximos de cada celda grupo x columna sumando las cotas locales.

    N (n,), X (n,R) y T (n,C) con filas que suman 1. Devuelve votes_lo/votes_hi (R,C),
    group_size (R,) = sum N X y col_total (C,) = sum N T.
    """
    lo, hi = local_bounds(X[:, :, None], T[:, None, :])
    w = (N[:, None] * X)[:, :, None]
    return {
        "votes_lo": np.nansum(w * lo, axis=0),
        "votes_hi": np.nansum(w * hi, axis=0),
        "group_size": (N[:, None] * X).sum(axis=0),
        "col_total": (N[:, None] * T).sum(axis=0),
    }


def rate_bounds(agg: dict) -> tuple[np.ndarray, np.ndarray]:
    """Cotas agregadas de P(columna | grupo) a partir de aggregate_arrays."""
    with np.errstate(divide="ignore", invalid="ignore"):
        g = agg["group_size"][:, None]
        return agg["votes_lo"] / g, agg["votes_hi"] / g


def bounds_frame(N, X, T, rows, cols, scopes: dict[str, np.ndarray]) -> pd.DataFrame:
    """Tabla larga de cotas por ambito (ES, CCAA...): doble lectura P(col|grupo) y P(grupo|col)."""
    frames = []
    for scope, mask in scopes.items():
        if mask.sum() == 0:
            continue
        agg = aggregate_arrays(N[mask], X[mask], T[mask])
        lo, hi = rate_bounds(agg)
        with np.errstate(divide="ignore", invalid="ignore"):
            glo = agg["votes_lo"] / agg["col_total"][None, :]
            ghi = agg["votes_hi"] / agg["col_total"][None, :]
        R, C = lo.shape
        frames.append(pd.DataFrame({
            "scope": scope,
            "group": np.repeat(rows, C),
            "column": np.tile(cols, R),
            "p_col_given_group_min": lo.ravel(),
            "p_col_given_group_max": hi.ravel(),
            "p_group_given_col_min": glo.ravel(),
            "p_group_given_col_max": ghi.ravel(),
            "votes_min": agg["votes_lo"].ravel(),
            "votes_max": agg["votes_hi"].ravel(),
            "group_size": np.repeat(agg["group_size"], C),
            "col_total": np.tile(agg["col_total"], R),
            "n_units": int(mask.sum()),
        }))
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


# ---------------------------------------------------------------------------- insumos
def compositional_partitions(socio: pd.DataFrame) -> dict[str, tuple[pd.DataFrame, str]]:
    """Particiones del electorado en grupos (filas suman 1). Valor: (X, variable fuente)."""
    parts = {}
    if set(AGE_COLS) <= set(socio.columns):
        a = socio[list(AGE_COLS)].astype(float)
        adult = a.sum(axis=1)
        x = a.div(adult.where(adult > 0), axis=0).rename(columns=AGE_COLS)
        parts["edad"] = (x.dropna(), "pct_18_29, pct_30_44, pct_45_64, pct_65_plus (reescalados a poblacion 18+)")
        if "pct_80_plus" in socio.columns:
            p80 = (socio["pct_80_plus"] / adult.where(adult > 0)).clip(0, 1)
            parts["edad_80"] = (pd.DataFrame({"80+": p80, "18-79": 1 - p80}).dropna(),
                                "pct_80_plus / poblacion 18+")
    if "pct_estudios_superiores" in socio.columns:
        sup = socio["pct_estudios_superiores"].astype(float).clip(0, 1)
        parts["estudios"] = (pd.DataFrame({"superiores": sup, "no_superiores": 1 - sup}).dropna(),
                             "pct_estudios_superiores")
    return parts


def contextual_partitions(socio: pd.DataFrame, censo: pd.Series) -> dict[str, tuple[pd.DataFrame, str, np.ndarray]]:
    """Deciles de electorado (ponderados por censo) de variables de contexto -> X one-hot."""
    parts = {}
    for name, (var, _label) in CONTEXTUAL.items():
        if var not in socio.columns or socio[var].notna().sum() < 20:
            continue
        v = socio[var].astype(float)
        bins = weighted_quantile_bins(v, censo.reindex(v.index).fillna(0))
        ok = bins.notna()
        if bins[ok].nunique() < 2:
            continue
        onehot = pd.get_dummies(bins[ok].astype(int)).astype(float)
        onehot.columns = [f"D{c}" for c in onehot.columns]
        thresholds = v[ok].groupby(bins[ok]).max().to_numpy()
        parts[name] = (onehot, var, thresholds)
    return parts


def profile_inputs(ctx: Context, eid: str) -> dict | None:
    """Unidad, censo, recuentos por categoria y particiones de grupos para una eleccion."""
    if ("profile_inputs", eid) in ctx._cache:
        return ctx._cache[("profile_inputs", eid)]
    info = ctx.detect((eid,), need_socio=True)
    if info is None:
        return None
    unit = info["unit"]
    w = ctx.wide(eid, unit).loc[info["codes"]]
    counts = category_counts(w)
    N = counts.sum(axis=1)
    keep = N > 0
    w, counts, N = w[keep], counts[keep], N[keep]
    socio = ctx.socio(unit).reindex(w.index)
    out = {
        "eid": eid, "info": info, "unit": unit, "wide": w, "counts": counts, "N": N, "socio": socio,
        "T": counts.div(N, axis=0), "data_status": str(w["data_status"].iat[0]),
        "compositional": compositional_partitions(socio),
        "contextual": contextual_partitions(socio, N),
    }
    ctx._cache[("profile_inputs", eid)] = out
    return out


def transfer_inputs(ctx: Context) -> dict | None:
    """Shares 2023 (origen) y 2026 (destino) sobre su propio censo, alineados por unidad comun."""
    info = ctx.detect((E23, E26), need_socio=False)
    if info is None:
        return None
    unit = info["unit"]
    w23 = ctx.wide(E23, unit).loc[info["codes"]]
    w26 = ctx.wide(E26, unit).loc[info["codes"]]
    c23, c26 = category_counts(w23), category_counts(w26)
    n23, n26 = c23.sum(axis=1), c26.sum(axis=1)
    keep = (n23 > 0) & (n26 > 0)
    c23, c26, n23, n26 = c23[keep], c26[keep], n23[keep], n26[keep]
    return {
        "info": info, "unit": unit,
        "X": c23.div(n23, axis=0), "T": c26.div(n26, axis=0), "N": n26,
        "censo_2023": float(w23.loc[keep[keep].index, "censo"].sum()),
        "censo_2026": float(w26.loc[keep[keep].index, "censo"].sum()),
        "prov_code": w26.loc[keep[keep].index, "prov_code"],
        "ccaa_code": w26.loc[keep[keep].index, "ccaa_code"],
        "data_status": str(w26["data_status"].iat[0]),
    }


def _scopes(ccaa: pd.Series, with_ccaa: bool) -> dict[str, np.ndarray]:
    scopes = {"ES": np.ones(len(ccaa), dtype=bool)}
    if with_ccaa:
        for code in sorted(ccaa.dropna().unique()):
            scopes[str(code)] = (ccaa == code).to_numpy()
    return scopes


def active_categories(N: pd.Series, T: pd.DataFrame) -> list[str]:
    """Categorias con algun voto (FRENTE_AMPLIO y SALF no existen en 2023)."""
    return list(T.columns[(T.mul(N, axis=0).sum() > 0).to_numpy()])


def run(ctx: Context) -> pd.DataFrame:
    frames = []
    for eid in ctx.available_elections():
        pi = profile_inputs(ctx, eid)
        if pi is None:
            ctx.warnings.append(f"Duncan-Davis perfiles {eid}: sin granularidad comun con INE")
            continue
        for name, (X, source) in pi["compositional"].items():
            idx = X.index
            f = bounds_frame(pi["N"][idx].to_numpy(), X.to_numpy(), pi["T"].loc[idx].to_numpy(),
                             list(X.columns), CATEGORIES, _scopes(pi["wide"].loc[idx, "ccaa_code"], True))
            f = f[f["column"].isin(active_categories(pi["N"][idx], pi["T"].loc[idx]))]
            frames.append(f.assign(group_set=name, group_type="compositional", x_source=source))
        for name, (X, source, _thr) in pi["contextual"].items():
            idx = X.index
            f = bounds_frame(pi["N"][idx].to_numpy(), X.to_numpy(), pi["T"].loc[idx].to_numpy(),
                             list(X.columns), CATEGORIES, _scopes(pi["wide"].loc[idx, "ccaa_code"], False))
            f = f[f["column"].isin(active_categories(pi["N"][idx], pi["T"].loc[idx]))]
            frames.append(f.assign(group_set=name, group_type="contextual_decile", x_source=source))
        for f in frames:
            if "analysis" not in f.columns:
                f["analysis"] = "profile"
                f["election_id"] = eid
                f["unit"] = pi["unit"]
                f["data_status"] = pi["data_status"]
    ti = transfer_inputs(ctx)
    if ti is not None:
        f = bounds_frame(ti["N"].to_numpy(), ti["X"].to_numpy(), ti["T"].to_numpy(), CATEGORIES, CATEGORIES,
                         _scopes(ti["ccaa_code"], True))
        f = f[f["group"].isin(active_categories(ti["N"], ti["X"])) & f["column"].isin(active_categories(ti["N"], ti["T"]))]
        frames.append(f.assign(group_set="origen_2023", group_type="origin_2023", x_source="voto 2023 / censo 2023",
                               analysis="transfer", election_id=TRANSFER_ID, unit=ti["unit"],
                               data_status=ti["data_status"]))
    else:
        ctx.warnings.append("Duncan-Davis transferencias: falta 2023 o 2026 a nivel comun")
    if not frames:
        return pd.DataFrame()
    out = pd.concat(frames, ignore_index=True)
    out["epistemic_level"] = "bounds_exact"
    return out

