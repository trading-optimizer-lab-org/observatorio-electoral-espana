"""Modelos multivariables (WLS) + HistGradientBoosting + SHAP, epistemic_level="observed".

Variable objetivo: % sobre validos (en puntos) de PP, PSOE, VOX, SUMAR+PODEMOS, participacion y su
variacion 2023->2026, por unidad comun (cusec o cumun). Ponderacion por censo.
- WLS (statsmodels): variables estandarizadas (z ponderado), efectos fijos de CCAA como control de
  confusores regionales (no se reportan), p-valores y R^2.
- HistGradientBoostingRegressor: validacion cruzada agrupada por provincia (sin fuga espacial) y SHAP
  (TreeExplainer) sobre muestra estratificada por provincia: importancia = media |SHAP|, direccion =
  correlacion entre el valor de la variable y su SHAP.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import shap
import statsmodels.api as sm
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.metrics import r2_score
from sklearn.model_selection import GroupKFold

from analysis.data import E23, E26, Context, valid_shares, weighted_quantile_bins
from analysis.extreme_sections import RESULT_KEYS, pooled_shares, common_frame

FEATURES = {
    "renta_neta_media_persona": "Renta neta media por persona",
    "gini": "Índice de Gini",
    "pct_ingresos_pensiones": "% ingresos por pensiones",
    "pct_18_29": "% población 18-29",
    "pct_65_plus": "% población 65+",
    "pct_extranjeros": "% población extranjera",
    "pct_estudios_superiores": "% estudios superiores",
    "tasa_paro_registrado": "Tasa de paro registrado",
    "log_densidad": "Densidad (log)",
    "dist_capital_km": "Distancia a la capital (km)",
    "precio_alquiler_m2": "Alquiler EUR/m2",
    "delta_renta_5y_pct": "Variación renta 5 años (%)",
    "delta_extranjeros_5y_pp": "Variación extranjeros 5 años (pp)",
    "pct_viviendas_alquiler": "% viviendas en alquiler",
    "tamano_medio_hogar": "Tamaño medio del hogar",
    "pct_hogares_unipersonales": "% hogares unipersonales",
    "pct_autonomos_reta": "% autónomos (RETA)",
    "pct_afiliados_agrario": "% afiliados agrarios",
}
# pct_viviendas_propiedad queda fuera de los modelos: es casi 1 - alquiler (colinealidad); si entra en
# deciles y secciones extremas.
GEO_FEATURES = {"lat": "Latitud", "lon": "Longitud"}
TARGET_PARTIES = {"PP": "PP", "PSOE": "PSOE", "VOX": "VOX", "SUMAR_PODEMOS": "SUMAR+PODEMOS",
                  "FRENTE_AMPLIO": "Frente Amplio", "SALF": "Se Acabó la Fiesta", "PARTICIPACION": "Participación"}
DECILE_VARS = ["renta_neta_media_persona", "pct_ingresos_pensiones", "pct_65_plus", "pct_18_29",
               "pct_extranjeros", "pct_estudios_superiores", "tasa_paro_registrado", "densidad_hab_km2",
               "delta_renta_5y_pct", "delta_extranjeros_5y_pp", "pct_viviendas_alquiler",
               "pct_viviendas_propiedad", "tamano_medio_hogar", "pct_hogares_unipersonales",
               "pct_autonomos_reta", "pct_afiliados_agrario"]
WLS_MIN_COVERAGE = 0.8
HGB_MIN_COVERAGE = 0.5
SHAP_SAMPLE = 3000
CV_FOLDS = 5
HGB_PARAMS = dict(max_iter=300, learning_rate=0.06, max_leaf_nodes=31, min_samples_leaf=40, l2_regularization=1.0)


def _targets(cf: dict) -> pd.DataFrame:
    shares = {e: valid_shares(w) * 100 for e, w in cf["wides"].items()}
    t = pd.DataFrame(index=cf["socio"].index)
    for e, s in shares.items():
        yr = e[:4]
        for p in TARGET_PARTIES:
            if s[p].fillna(0).abs().sum() > 0:  # FRENTE_AMPLIO y SALF no concurren en 2023
                t[f"{p}_{yr}"] = s[p]
    if E23 in shares and E26 in shares:
        for p in TARGET_PARTIES:
            if f"{p}_{E23[:4]}" in t and f"{p}_{E26[:4]}" in t:  # sin 2023 el delta repetiria el nivel 2026
                t[f"delta_{p}"] = shares[E26][p] - shares[E23][p]
    return t


def _target_label(name: str) -> str:
    if name.startswith("delta_"):
        return f"Variación {TARGET_PARTIES[name[6:]]} 2023->2026 (pp)"
    p, yr = name.rsplit("_", 1)
    return f"{TARGET_PARTIES[p]} {yr} (% válidos)"


def _features(socio: pd.DataFrame) -> pd.DataFrame:
    f = socio.copy()
    if "densidad_hab_km2" in f.columns:
        f["log_densidad"] = np.log1p(f["densidad_hab_km2"].clip(lower=0))
    return f


def _wstd(x: pd.DataFrame, w: pd.Series) -> pd.DataFrame:
    m = (x.mul(w, axis=0)).sum() / w.sum()
    sd = np.sqrt(((x - m) ** 2).mul(w, axis=0).sum() / w.sum())
    return (x - m) / sd.replace(0, np.nan)


def fit_wls(y: pd.Series, X: pd.DataFrame, w: pd.Series, ccaa: pd.Series) -> dict:
    ok = y.notna() & X.notna().all(axis=1) & (w > 0)
    y, X, w, ccaa = y[ok], X[ok], w[ok], ccaa[ok]
    Xz = _wstd(X, w).dropna(axis=1, how="all")
    yz = _wstd(y.to_frame(), w).iloc[:, 0]
    design = Xz
    if ccaa.nunique() > 1:
        design = design.join(pd.get_dummies(ccaa, prefix="ccaa", drop_first=True).astype(float))
    model = sm.WLS(yz, sm.add_constant(design), weights=w).fit()
    return {"r2": float(model.rsquared), "n": int(ok.sum()),
            "coefs": [{"feature": c, "coef_std": float(model.params[c]), "p_value": float(model.pvalues[c])}
                      for c in Xz.columns]}


def fit_hgb_shap(y: pd.Series, X: pd.DataFrame, w: pd.Series, groups: pd.Series, seed: int) -> dict:
    ok = y.notna() & (w > 0)
    y, X, w, groups = y[ok], X[ok], w[ok], groups[ok]
    params = {**HGB_PARAMS, "random_state": seed}
    cv_scores = []
    n_splits = min(CV_FOLDS, groups.nunique())
    if n_splits >= 2:
        for tr, te in GroupKFold(n_splits=n_splits).split(X, y, groups):
            m = HistGradientBoostingRegressor(**params).fit(X.iloc[tr], y.iloc[tr], sample_weight=w.iloc[tr])
            cv_scores.append(r2_score(y.iloc[te], m.predict(X.iloc[te]), sample_weight=w.iloc[te]))
    model = HistGradientBoostingRegressor(**params).fit(X, y, sample_weight=w)
    frac = min(1.0, SHAP_SAMPLE / len(X))
    sample = X.groupby(groups, group_keys=False).sample(frac=frac, random_state=seed) if frac < 1 else X
    sv = np.asarray(shap.TreeExplainer(model).shap_values(sample))
    importance = []
    for j, c in enumerate(X.columns):
        xv = sample[c].to_numpy(dtype=float)
        okj = ~np.isnan(xv)
        direction = (float(np.corrcoef(xv[okj], sv[okj, j])[0, 1])
                     if okj.sum() > 2 and np.std(xv[okj]) > 0 and np.std(sv[okj, j]) > 0 else float("nan"))
        importance.append({"feature": c, "shap_mean_abs": float(np.abs(sv[:, j]).mean()), "shap_direction": direction})
    return {"cv_r2": float(np.mean(cv_scores)) if cv_scores else float("nan"),
            "cv_r2_folds": [float(s) for s in cv_scores], "n": int(len(X)), "n_shap": int(len(sample)),
            "importance": sorted(importance, key=lambda d: -d["shap_mean_abs"])}


def decile_table(cf: dict) -> pd.DataFrame:
    """Voto observado por decil de electorado (ponderado por censo) de cada variable socioeconomica."""
    rows = []
    for e, w in cf["wides"].items():
        for var in DECILE_VARS:
            if var not in cf["socio"].columns or cf["socio"][var].notna().sum() < 20:
                continue
            v = cf["socio"][var].astype(float)
            bins = weighted_quantile_bins(v, w["censo"].astype(float))
            for d, idx in bins.dropna().groupby(bins.dropna()).groups.items():
                res = pooled_shares(w.loc[idx])
                for p in RESULT_KEYS:
                    rows.append({"election_id": e, "variable": var, "decile": int(d), "n_units": len(idx),
                                 "var_min": float(v[idx].min()), "var_max": float(v[idx].max()),
                                 "var_mean": float(v[idx].mean()), "party": p, "pct": res[p] * 100})
    return pd.DataFrame(rows)


def run(ctx: Context) -> tuple[pd.DataFrame, pd.DataFrame]:
    cf = common_frame(ctx)
    if cf is None:
        ctx.warnings.append("SHAP: sin unidad común electoral + INE")
        return pd.DataFrame(), pd.DataFrame()
    feats = _features(cf["socio"])
    w = cf["wides"][cf["elections"][-1]]["censo"].astype(float)
    ccaa = cf["wides"][cf["elections"][-1]]["ccaa_code"].astype(str)
    prov = cf["wides"][cf["elections"][-1]]["prov_code"].astype(str)
    cover = {c: feats[c].notna().mean() for c in {**FEATURES, **GEO_FEATURES} if c in feats.columns}
    varying = {c for c in cover if feats[c].nunique(dropna=True) > 1}
    wls_cols = [c for c in FEATURES if c in varying and cover[c] >= WLS_MIN_COVERAGE]
    hgb_cols = [c for c in {**FEATURES, **GEO_FEATURES} if c in varying and cover[c] >= HGB_MIN_COVERAGE]
    rows = []
    targets = _targets(cf)
    for t in targets.columns:
        y = targets[t]
        base = {"target": t, "target_label": _target_label(t), "unit": cf["unit"]}
        if wls_cols:
            r = fit_wls(y, feats[wls_cols].astype(float), w, ccaa)
            for c in r["coefs"]:
                rows.append({**base, "model": "wls", **c, "r2": r["r2"], "n_units": r["n"]})
        if hgb_cols:
            r = fit_hgb_shap(y, feats[hgb_cols].astype(float), w, prov, ctx.seed)
            for rank, c in enumerate(r["importance"], 1):
                rows.append({**base, "model": "hgb_shap", **c, "rank": rank, "r2": r["cv_r2"], "n_units": r["n"],
                             "n_shap": r["n_shap"]})
    out = pd.DataFrame(rows)
    if len(out):
        out["feature_label"] = out["feature"].map({**FEATURES, **GEO_FEATURES})
        out["epistemic_level"] = "observed"
    return out, decile_table(cf)
