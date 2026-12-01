"""Salto 3: micro-arquetipos de secciones (o municipios), 100 % observados, cero inferencia.

KMeans reproducible (random_state fijo, n_init=10) sobre variables reales estandarizadas. k se elige
entre K_CANDIDATES por silueta sobre una muestra fija. Los huecos se imputan con la mediana solo para
agrupar; los perfiles publicados usan los valores reales. Ids ordenados por renta del centroide
(A01 = mas rica) y etiquetas en espanol generadas desde los centroides.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.metrics import silhouette_score

from analysis.data import E23, E26, Context
from analysis.extreme_sections import RESULT_KEYS, common_frame, pooled_shares

# variable -> (alto, muy alto, bajo, muy bajo): textos para la web, con tildes
CLUSTER_FEATURES = {
    "log_renta": ("renta alta", "renta muy alta", "renta baja", "renta muy baja"),
    "delta_renta_5y_pct": ("renta al alza", "renta en fuerte subida", "renta estancada", "renta a la baja"),
    "pct_65_plus": ("envejecida", "muy envejecida", "joven", "muy joven"),
    "pct_extranjeros": ("con bastante población extranjera", "con mucha población extranjera",
                        "con poca población extranjera", "casi sin población extranjera"),
    "delta_extranjeros_5y_pp": ("inmigración creciente", "inmigración en fuerte aumento",
                                "inmigración estable", "inmigración en retroceso"),
    "pct_viviendas_alquiler": ("con bastante alquiler", "de alquiler", "de propietarios", "muy de propietarios"),
    "pct_estudios_superiores": ("universitaria", "muy universitaria", "con pocos universitarios",
                                "con muy pocos universitarios"),
    "log_densidad": ("urbana", "urbana densa", "rural", "rural dispersa"),
}
PROFILE_VARS = ["renta_neta_media_persona", "delta_renta_5y_pct", "edad_media", "pct_18_29", "pct_65_plus",
                "pct_extranjeros", "delta_extranjeros_5y_pp", "pct_viviendas_alquiler", "pct_viviendas_propiedad",
                "pct_estudios_superiores", "tasa_paro_registrado", "pct_ingresos_pensiones",
                "pct_hogares_unipersonales", "tamano_medio_hogar", "pct_autonomos_reta", "pct_afiliados_agrario",
                "densidad_hab_km2"]
K_CANDIDATES = (12, 14)
MIN_COVERAGE = 0.5
SILHOUETTE_SAMPLE = 5000
STRONG, MILD = 1.0, 0.5


def _matrix(socio: pd.DataFrame) -> pd.DataFrame:
    f = pd.DataFrame(index=socio.index)
    if "renta_neta_media_persona" in socio.columns:
        f["log_renta"] = np.log(socio["renta_neta_media_persona"].where(socio["renta_neta_media_persona"] > 0))
    if "densidad_hab_km2" in socio.columns:
        f["log_densidad"] = np.log1p(socio["densidad_hab_km2"].clip(lower=0))
    for c in CLUSTER_FEATURES:
        if c not in f.columns and c in socio.columns:
            f[c] = socio[c].astype(float)
    keep = [c for c in CLUSTER_FEATURES if c in f.columns and f[c].notna().mean() >= MIN_COVERAGE
            and f[c].nunique(dropna=True) > 1]
    return f[keep]


def describe(z: pd.Series) -> tuple[str, list[dict]]:
    """Etiqueta desde el centroide estandarizado: hasta 3 rasgos con |z| >= 0.5, de mayor a menor."""
    desc = []
    for feat in z.abs().sort_values(ascending=False).index[:3]:
        v = float(z[feat])
        if abs(v) < MILD:
            break
        strong = abs(v) >= STRONG
        text = CLUSTER_FEATURES[feat][(0 if v > 0 else 2) + int(strong)]
        desc.append({"feature": feat, "z": round(v, 2), "text": text})
    if not desc:
        return "Perfil medio", desc
    label = ", ".join(d["text"] for d in desc)
    return label[0].upper() + label[1:], desc


def run(ctx: Context) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    cf = common_frame(ctx)
    if cf is None:
        ctx.warnings.append("Arquetipos: sin unidad común electoral + INE")
        return pd.DataFrame(), pd.DataFrame(), {}
    feats = _matrix(cf["socio"])
    n = len(feats)
    ks = [k for k in K_CANDIDATES if k * 5 <= n]
    if feats.shape[1] < 3 or not ks:
        ctx.warnings.append(f"Arquetipos: datos insuficientes ({feats.shape[1]} variables, {n} unidades)")
        return pd.DataFrame(), pd.DataFrame(), {}
    filled = feats.fillna(feats.median())
    Z = ((filled - filled.mean()) / filled.std(ddof=0)).to_numpy()
    rng = np.random.default_rng(ctx.seed)
    sample = rng.choice(n, size=min(n, SILHOUETTE_SAMPLE), replace=False)
    fits = {}
    for k in ks:
        km = KMeans(n_clusters=k, n_init=10, random_state=ctx.seed).fit(Z)
        fits[k] = (km, float(silhouette_score(Z[sample], km.labels_[sample])))
    k = max(fits, key=lambda kk: fits[kk][1])
    km = fits[k][0]
    centroids = pd.DataFrame(km.cluster_centers_, columns=feats.columns)
    order = centroids[feats.columns[0]].sort_values(ascending=False).index  # A01 = mayor valor de la 1a variable
    ids = {old: f"A{i + 1:02d}" for i, old in enumerate(order)}
    assign = pd.Series(km.labels_, index=feats.index).map(ids)

    socio, wides = cf["socio"], cf["wides"]
    e_last = cf["elections"][-1]
    pop = socio["poblacion_total"].fillna(0) if "poblacion_total" in socio.columns else pd.Series(1.0, index=socio.index)
    rows, labels, used = [], {}, set()
    for old in order:
        aid = ids[old]
        idx = assign.index[assign == aid]
        label, desc = describe(centroids.loc[old])
        if label in used:
            label = f"{label} ({aid})"
        used.add(label)
        labels[aid] = {"label": label, "descriptors": desc,
                       "centroid_z": {c: round(float(centroids.at[old, c]), 3) for c in feats.columns}}
        res = {e: pooled_shares(w.loc[idx]) for e, w in wides.items()}
        base = {"archetype_id": aid, "label": label, "k": k, "unit": cf["unit"], "n_units": len(idx),
                "poblacion": float(pop[idx].sum()), "censo": float(wides[e_last].loc[idx, "censo"].sum())}
        for v in PROFILE_VARS:
            if v in socio.columns:
                x, wv = socio.loc[idx, v].astype(float), pop[idx].where(socio.loc[idx, v].notna(), 0)
                base[f"perfil_{v}"] = float((x.fillna(0) * wv).sum() / wv.sum()) if wv.sum() > 0 else np.nan
        for p in RESULT_KEYS:
            p23 = res[E23][p] if E23 in res else np.nan
            p26 = res[E26][p] if E26 in res else np.nan
            rows.append({**base, "party": p, "pct_2023": p23, "pct_2026": p26, "delta_pp": (p26 - p23) * 100})
    out = pd.DataFrame(rows)
    out["epistemic_level"] = "observed"
    units = pd.DataFrame({"unit_code": assign.index, "archetype_id": assign.to_numpy(), "unit": cf["unit"]})
    meta = {"k": k, "k_candidates": list(K_CANDIDATES), "silhouette": {kk: round(v[1], 4) for kk, v in fits.items()},
            "features": list(feats.columns), "unit": cf["unit"], "n_units": n, "labels": labels,
            "imputation": "mediana solo para agrupar; perfiles con valores reales"}
    return out, units, meta
