"""JSON compactos para GitHub Pages (web/site_data/). Porcentajes siempre en escala 0-100.

Convenciones comunes: claves de codigos territoriales como string con ceros, nulos como null,
intervalos como [min, max], "epistemic_level" en cada bloque.
"""
from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from analysis import ecological_rxc as rx
from analysis import stratified
from analysis.data import (CATEGORIES, E23, E26, ELECTION_DATES, ELECTION_LABELS, ELECTIONS, PARTIES, Context,
                           valid_shares)
from analysis.duncan_davis import CONTEXTUAL
from analysis.extreme_sections import EXTREMES
from analysis.multivariable_shap import FEATURES, GEO_FEATURES

MAP_PARTIES = PARTIES + ["SUMAR_PODEMOS", "OTROS"]
GROUP_SET_LABELS = {
    "edad": "Tramos de edad", "edad_80": "Mayores de 80", "estudios": "Estudios superiores",
    **{k: v[1] for k, v in CONTEXTUAL.items()},
}
SITE_BUDGET_BYTES = 12 * 1024 * 1024
# Colores de reserva: manda el color oficial de party_mapping (catalogo de la difusion del 29N) si existe.
DEFAULT_COLORS = {"PP": "#1d84ce", "PSOE": "#e30613", "VOX": "#63be21", "SUMAR": "#e51c55", "PODEMOS": "#6c2a76",
                  "FRENTE_AMPLIO": "#D91E63", "SALF": "#7A5C38", "ERC": "#ffb232", "JUNTS": "#00c3b2",
                  "EH_BILDU": "#2bbfa4", "PNV": "#4aae4a", "BNG": "#76b3dd", "CC": "#ffd700", "UPN": "#0d4c8c",
                  "ADELANTE_ANDALUCIA": "#24c87f", "COMPROMIS": "#f15722", "PACMA": "#8da000",
                  "SUMAR_PODEMOS": "#a3195b", "OTROS": "#9e9e9e", "ABSTENCION": "#d0d0d0"}
# Nombre canonico por familia: party_mapping trae la primera sigla territorial (PSC-PSOE, ARAMES-FRONT AMPLI...).
CANONICAL_NAMES = {"PP": "PP", "PSOE": "PSOE", "VOX": "Vox", "SUMAR": "Sumar", "FRENTE_AMPLIO": "Frente Amplio",
                   "PODEMOS": "Podemos", "SALF": "Se Acabó la Fiesta", "ERC": "ERC", "JUNTS": "Junts",
                   "EH_BILDU": "EH Bildu", "PNV": "PNV", "BNG": "BNG", "ADELANTE_ANDALUCIA": "Adelante Andalucía",
                   "COMPROMIS": "Compromís", "CC": "Coalición Canaria", "UPN": "UPN", "PACMA": "PACMA",
                   "SUMAR_PODEMOS": "Sumar + Podemos", "OTROS": "Otros", "ABSTENCION": "Abstención"}
TOP_CHANGE_PARTIES = ["PP", "PSOE", "VOX", "SUMAR", "FRENTE_AMPLIO", "PODEMOS", "SALF"]


def num(x, nd: int = 2):
    if x is None:
        return None
    try:
        f = float(x)
    except (TypeError, ValueError):
        return None
    return round(f, nd) if math.isfinite(f) else None


def pct(x, nd: int = 2):
    v = num(x, 8)
    return None if v is None else round(v * 100, nd)


def interval(lo, hi, nd: int = 2, scale: float = 100.0):
    a, b = num(lo, 10), num(hi, 10)
    return None if a is None or b is None else [round(a * scale, nd), round(b * scale, nd)]


def write_json(path: Path, obj) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    path.write_text(text, encoding="utf-8")
    return len(text.encode("utf-8"))


def party_info(ctx: Context) -> dict[str, dict]:
    info = {k: {"name": CANONICAL_NAMES.get(k, k), "color": c} for k, c in DEFAULT_COLORS.items()}
    pm = ctx.inputs.get("party_map")
    if pm is not None and "party_family" in pm.columns:
        for fam, g in pm.groupby("party_family"):
            name = CANONICAL_NAMES.get(fam) or (
                g["party_name"].dropna().iloc[0] if "party_name" in g and g["party_name"].notna().any() else fam)
            color = g["color_hex"].dropna().iloc[0] if "color_hex" in g and g["color_hex"].notna().any() else None
            info[fam] = {"name": str(name), "color": str(color or info.get(fam, {}).get("color", "#9e9e9e"))}
    info["SUMAR_PODEMOS"] = {"name": CANONICAL_NAMES["SUMAR_PODEMOS"], "color": DEFAULT_COLORS["SUMAR_PODEMOS"]}
    info["OTROS"] = {"name": CANONICAL_NAMES["OTROS"], "color": DEFAULT_COLORS["OTROS"],
                     "note": "En perfiles y transferencias (sobre censo) incluye blanco y nulo"}
    info["ABSTENCION"] = {"name": CANONICAL_NAMES["ABSTENCION"], "color": DEFAULT_COLORS["ABSTENCION"]}
    return info


# ---------------------------------------------------------------------------- overview
def _national(ctx: Context, eid: str) -> dict | None:
    w = ctx.wide(eid, "prov_code", scopes=("total", "resident"))
    if w is None:
        return None
    tot = {c: float(w[c].sum()) for c in ("censo", "votantes", "validos", "blancos", "nulos")}
    votes = {c[2:]: float(w[c].sum()) for c in w.columns if c.startswith("v_")}
    seats = {}
    d = ctx._filtered("res_prov", eid, ("total", "resident"))
    if d is not None and "escanos_oficiales" in d.columns:
        seats = d.groupby("party_family")["escanos_oficiales"].sum().to_dict()
    pinfo = party_info(ctx)
    parties = [{"party": p, "name": pinfo.get(p, {}).get("name", p), "color": pinfo.get(p, {}).get("color"),
                "votos": int(v), "pct_validos": pct(v / tot["validos"]) if tot["validos"] else None,
                "escanos": int(seats[p]) if p in seats and pd.notna(seats[p]) else None}
               for p, v in sorted(votes.items(), key=lambda kv: -kv[1])]
    return {
        "label": ELECTION_LABELS[eid], "date": ELECTION_DATES[eid], "data_status": str(w["data_status"].iat[0]),
        "vote_scope": str(w["vote_scope"].iat[0]), "source_level": str(w["source"].iat[0]),
        **{k: int(v) for k, v in tot.items()},
        "participacion_pct": pct(tot["votantes"] / tot["censo"]) if tot["censo"] else None,
        "blancos_pct": pct(tot["blancos"] / tot["validos"]) if tot["validos"] else None,
        "nulos_pct": pct(tot["nulos"] / tot["votantes"]) if tot["votantes"] else None,
        "escanos_total": int(sum(v for v in seats.values() if pd.notna(v))) if seats else None,
        "parties": parties,
    }


def build_overview(ctx: Context, granularity: dict) -> dict:
    el = {e: _national(ctx, e) for e in ELECTIONS}
    el = {e: v for e, v in el.items() if v is not None}
    comparison = []
    if E23 in el and E26 in el:
        a = {p["party"]: p for p in el[E23]["parties"]}
        b = {p["party"]: p for p in el[E26]["parties"]}
        for p in sorted(set(a) | set(b), key=lambda k: -(b.get(k, a.get(k))["votos"])):
            pa, pb = a.get(p, {}), b.get(p, {})
            comparison.append({"party": p, "votos_2023": pa.get("votos"), "votos_2026": pb.get("votos"),
                               "pct_2023": pa.get("pct_validos"), "pct_2026": pb.get("pct_validos"),
                               "delta_pp": num((pb.get("pct_validos") or 0) - (pa.get("pct_validos") or 0)),
                               "escanos_2023": pa.get("escanos"), "escanos_2026": pb.get("escanos")})
    return {"epistemic_level": "observed", "elections": el, "comparison": comparison,
            **_comparable_participation(ctx, el), "granularity": granularity, "party_info": party_info(ctx)}


def _scope_participation(ctx: Context, eid: str, scope: str) -> float | None:
    """Participación (0-100) de eid solo con filas vote_scope == scope, del nivel más agregado que las tenga."""
    for level in ("prov_code", "cumun", "cusec"):
        w = ctx.wide(eid, level, scopes=(scope,))
        if w is not None and set(w["vote_scope"].astype(str)) == {scope} and w["censo"].sum() > 0:
            return pct(w["votantes"].sum() / w["censo"].sum())
    return None


def _comparable_participation(ctx: Context, el: dict) -> dict:
    """Delta de participación 2023 -> 2026 sobre el mismo ámbito de voto.

    Si una elección viene como 'total' (con CERA, cuya participación ronda el 2-5 %) y la otra como
    'resident', se comparan residentes con residentes: mezclarlos infla el delta en varios puntos.
    """
    out = {"participacion_delta_pp": None, "participacion_compare_scope": None,
           "participacion_2023_comparable_pct": None, "participacion_2026_comparable_pct": None}
    if E23 not in el or E26 not in el:
        return out
    scopes = {e: el[e]["vote_scope"] for e in (E23, E26)}
    if scopes[E23] == scopes[E26]:
        scope, comp = scopes[E23], {e: el[e]["participacion_pct"] for e in (E23, E26)}
    else:
        scope, comp = "resident", {}
        for e in (E23, E26):
            comp[e] = el[e]["participacion_pct"] if scopes[e] == "resident" else _scope_participation(ctx, e, "resident")
            el[e]["participacion_resident_pct"] = comp[e]
    out["participacion_compare_scope"] = scope
    out["participacion_2023_comparable_pct"] = comp[E23]
    out["participacion_2026_comparable_pct"] = comp[E26]
    if comp[E23] is not None and comp[E26] is not None:
        out["participacion_delta_pp"] = num(comp[E26] - comp[E23])
    return out


# ---------------------------------------------------------------------------- profiles
def _profile_rows(g: pd.DataFrame, nd: int = 2) -> list[dict]:
    return [{
        "group": r.group, "party": r.party, "votes": num(r.votes_est, 0),
        "p_party_given_group": pct(r.p_party_given_group, nd),
        "ci": interval(getattr(r, "p_party_given_group_ci_low", None), getattr(r, "p_party_given_group_ci_high", None), nd),
        "dd": interval(r.dd_party_given_group_min, r.dd_party_given_group_max, nd),
        "p_group_given_party": pct(r.p_group_given_party, nd),
        "ci_gp": interval(getattr(r, "p_group_given_party_ci_low", None),
                          getattr(r, "p_group_given_party_ci_high", None), nd),
        "dd_gp": interval(r.dd_group_given_party_min, r.dd_group_given_party_max, nd),
    } for r in g.itertuples()]


def build_profiles(profiles: pd.DataFrame, bounds: pd.DataFrame, granularity: dict) -> dict:
    out = {"epistemic_levels": {"compositional": "ecological_inferred + bounds_exact", "contextual_decile": "observed"},
           "categories": CATEGORIES, "not_identifiable": rx.NOT_IDENTIFIABLE, "elections": {}}
    if profiles.empty:
        return out
    for eid, pe in profiles.groupby("election_id", sort=True):
        sets = {}
        for gs, g in pe.groupby("group_set", sort=False):
            rows = _profile_rows(g)
            entry = {"label": GROUP_SET_LABELS.get(gs, gs), "type": g["group_type"].iat[0],
                     "epistemic_level": g["epistemic_level"].iat[0], "groups": list(dict.fromkeys(g["group"])),
                     "rows": rows}
            if "threshold_max" in g.columns and g["threshold_max"].notna().any():
                thr = g.drop_duplicates("group").set_index("group")["threshold_max"]
                entry["decile_upper_values"] = {k: num(v, 4) for k, v in thr.items()}
            if not bounds.empty and entry["type"] == "compositional":
                b = bounds[(bounds["election_id"] == eid) & (bounds["group_set"] == gs) & (bounds["scope"] != "ES")]
                entry["ccaa_bounds"] = [{"ccaa": r.scope, "group": r.group, "party": r.column,
                                         "dd": interval(r.p_col_given_group_min, r.p_col_given_group_max),
                                         "dd_gp": interval(r.p_group_given_col_min, r.p_group_given_col_max)}
                                        for r in b.itertuples()]
            sets[gs] = entry
        out["elections"][eid] = {"label": ELECTION_LABELS.get(eid, eid), "data_status": pe["data_status"].iat[0],
                                 "granularity": granularity.get("profiles", {}).get(eid), "group_sets": sets}
    return out


def build_profiles_stratified(strat: pd.DataFrame, skipped: list[dict]) -> dict:
    """Salto 2: un bloque por estrato (ccaa:XX, entorno:rural, ccaa_entorno:XX:rural)."""
    out = {"epistemic_level": "ecological_inferred + bounds_exact", "categories": CATEGORIES,
           "min_units": stratified.MIN_UNITS, "stratum_kinds": ["ccaa", "entorno", "ccaa_entorno"],
           "skipped": skipped, "elections": {}}
    if strat.empty:
        return out
    for eid, pe in strat.groupby("election_id", sort=True):
        strata = {}
        for sid, gst in pe.groupby("stratum", sort=False):
            f = gst.iloc[0]
            strata[sid] = {
                "kind": f.stratum_kind, "ccaa": f.ccaa_code, "entorno": f.tipo_entorno,
                "n_units": int(f.n_units), "censo": int(f.censo), "block_type": f.block_type,
                "n_blocks": int(f.n_blocks), "n_boot": int(f.n_boot),
                "group_sets": {gs: {"label": GROUP_SET_LABELS.get(gs, gs), "groups": list(dict.fromkeys(g["group"])),
                                    "fit_r2": num(g["fit_r2"].iat[0], 4), "rows": _profile_rows(g, 1)}
                               for gs, g in gst.groupby("group_set", sort=False)}}
        out["elections"][eid] = {"unit": pe["unit"].iat[0], "data_status": pe["data_status"].iat[0], "strata": strata}
    return out


def build_archetypes(arch: pd.DataFrame, meta: dict) -> dict:
    """Salto 3: micro-arquetipos observados. Perfil en unidades reales (pct_* en 0-100)."""
    out = {"epistemic_level": "observed", "meta": {k: v for k, v in meta.items() if k != "labels"}, "archetypes": []}
    if arch.empty:
        return out
    for aid, g in arch.groupby("archetype_id", sort=True):
        f = g.iloc[0]
        profile = {}
        for c in g.columns:
            if c.startswith("perfil_"):
                var = c[7:]
                profile[var] = pct(f[c], 2) if var.startswith(("pct_", "tasa_")) else num(f[c], 2)
        part = g[g["party"] == "PARTICIPACION"].iloc[0]
        out["archetypes"].append({
            "id": aid, "label": f.label, "descriptors": meta["labels"][aid]["descriptors"],
            "centroid_z": meta["labels"][aid]["centroid_z"], "n_units": int(f.n_units),
            "poblacion": int(f.poblacion), "censo": int(f.censo), "profile": profile,
            "participacion_2023": pct(part.pct_2023), "participacion_2026": pct(part.pct_2026),
            "results": [{"party": r.party, "pct_2023": pct(r.pct_2023), "pct_2026": pct(r.pct_2026),
                         "delta_pp": num(r.delta_pp)} for r in g.itertuples() if r.party != "PARTICIPACION"]})
    return out


# ---------------------------------------------------------------------------- transfers
def _top_changes(ctx: Context, level: str, min_censo: int, n: int = 10) -> list[dict]:
    w23, w26 = ctx.wide(E23, level), ctx.wide(E26, level)
    if w23 is None or w26 is None:
        return []
    idx = w23.index.intersection(w26.index)
    idx = idx[w26.loc[idx, "censo"] >= min_censo]
    s23, s26 = valid_shares(w23.loc[idx]), valid_shares(w26.loc[idx])
    name_col = "prov_name" if level == "prov_code" else "mun_name"
    out = []
    for p in TOP_CHANGE_PARTIES + ["SUMAR_PODEMOS", "PARTICIPACION"]:
        d = (s26[p] - s23[p]) * 100
        for code in d.abs().sort_values(ascending=False).index[:n]:
            out.append({"party": p, "code": code,
                        "name": str(w26.at[code, name_col]) if name_col in w26.columns else None,
                        "pct_2023": pct(s23.at[code, p]), "pct_2026": pct(s26.at[code, p]), "delta_pp": num(d[code])})
    return out


def build_transfers(ctx: Context, transfers: pd.DataFrame, granularity: dict) -> dict:
    pinfo = party_info(ctx)
    out = {"epistemic_level": "ecological_inferred", "categories": CATEGORIES,
           "granularity": granularity.get("transfers"), "nodes": [], "links": [], "flows": [], "loyalty": [],
           "top_changes": {"provincias": _top_changes(ctx, "prov_code", 0),
                           "municipios": _top_changes(ctx, "cumun", 1000)}}
    if transfers.empty:
        return out
    out["meta"] = {"unit": transfers["unit"].iat[0], "n_units": int(transfers["n_units"].iat[0]),
                   "n_boot": int(transfers["n_boot"].iat[0]), "fit_r2": num(transfers["fit_r2"].iat[0], 4),
                   "censo_2023": int(transfers["censo_2023"].iat[0]), "censo_2026": int(transfers["censo_2026"].iat[0]),
                   "data_status_2026": transfers["data_status"].iat[0],
                   "base": "Proporciones de cada censo aplicadas al censo 2026 de las unidades comunes (sin CERA)"}
    out["origins"] = [c for c in CATEGORIES if c in set(transfers["origin"])]
    out["destinations"] = [c for c in CATEGORIES if c in set(transfers["destination"])]
    for yr, cats in (("2023", out["origins"]), ("2026", out["destinations"])):
        for c in cats:
            out["nodes"].append({"id": f"{yr}:{c}", "label": pinfo.get(c, {}).get("name", c), "party": c,
                                 "election": yr, "color": pinfo.get(c, {}).get("color")})
    pos = {n["id"]: i for i, n in enumerate(out["nodes"])}
    for r in transfers.itertuples():
        if r.votes_est and r.votes_est > 0.5:
            out["links"].append({"source": pos[f"2023:{r.origin}"], "target": pos[f"2026:{r.destination}"],
                                 "value": int(round(r.votes_est)),
                                 "ci": [num(r.votes_ci_low, 0), num(r.votes_ci_high, 0)]})
        flow = {"origin": r.origin, "destination": r.destination, "votes": num(r.votes_est, 0),
                "votes_ci": [num(r.votes_ci_low, 0), num(r.votes_ci_high, 0)],
                "pct_of_origin": pct(r.pct_of_origin), "ci": interval(r.pct_of_origin_ci_low, r.pct_of_origin_ci_high),
                "dd": interval(r.dd_pct_of_origin_min, r.dd_pct_of_origin_max),
                "pct_of_destination": pct(r.pct_of_destination),
                "ci_dest": interval(r.pct_of_destination_ci_low, r.pct_of_destination_ci_high),
                "dd_dest": interval(r.dd_pct_of_destination_min, r.dd_pct_of_destination_max)}
        out["flows"].append(flow)
        if r.is_loyalty:
            out["loyalty"].append({"party": r.origin, "pct": flow["pct_of_origin"], "ci": flow["ci"], "dd": flow["dd"]})
    return out


# ---------------------------------------------------------------------------- extremes / shap
def build_extremes(extremes: pd.DataFrame, granularity: dict) -> dict:
    out = {"epistemic_level": "observed", "granularity": granularity.get("common"), "variables": []}
    if extremes.empty:
        return out
    for key, label, var, direction in EXTREMES:
        e = extremes[extremes["key"] == key]
        if e.empty:
            continue
        tops = {}
        for top, t in e.groupby("top_pct"):
            f = t.iloc[0]
            tops[str(int(top))] = {
                "n_units": int(f.n_units), "n_units_total": int(f.n_units_total), "censo": int(f.censo),
                "threshold": num(f.threshold, 4), "var_mean": num(f.var_mean, 4),
                "var_national_median": num(f.var_national_median, 4),
                "results": [{"party": r.party, "pct_2023": pct(r.pct_2023), "pct_2026": pct(r.pct_2026),
                             "delta_pp": num(r.delta_pp)} for r in t.itertuples()]}
        out["variables"].append({"key": key, "label": label, "variable": var, "direction": direction, "tops": tops})
    return out


def build_shap(shap_df: pd.DataFrame, deciles: pd.DataFrame, granularity: dict) -> dict:
    out = {"epistemic_level": "observed", "granularity": granularity.get("common"),
           "feature_labels": {**FEATURES, **GEO_FEATURES}, "targets": [], "deciles": {}}
    if not shap_df.empty:
        for t, g in shap_df.groupby("target", sort=False):
            wls, hgb = g[g["model"] == "wls"], g[g["model"] == "hgb_shap"]
            out["targets"].append({
                "target": t, "label": g["target_label"].iat[0],
                "wls": None if wls.empty else {
                    "r2": num(wls["r2"].iat[0], 4), "n_units": int(wls["n_units"].iat[0]),
                    "controls": "efectos fijos de CCAA",
                    "coefs": [{"feature": r.feature, "coef_std": num(r.coef_std, 4), "p_value": num(r.p_value, 6)}
                              for r in wls.itertuples()]},
                "hgb": None if hgb.empty else {
                    "cv_r2": num(hgb["r2"].iat[0], 4), "n_units": int(hgb["n_units"].iat[0]),
                    "n_shap": int(hgb["n_shap"].iat[0]), "cv": "GroupKFold por provincia",
                    "importance": [{"feature": r.feature, "mean_abs_shap": num(r.shap_mean_abs, 4),
                                    "direction": num(r.shap_direction, 3)} for r in hgb.itertuples()]},
            })
    if not deciles.empty:
        for (eid, var), g in deciles.groupby(["election_id", "variable"], sort=False):
            rows = []
            for d, gd in g.groupby("decile"):
                f = gd.iloc[0]
                rows.append({"decile": int(d), "n_units": int(f.n_units), "var_min": num(f.var_min, 4),
                             "var_max": num(f.var_max, 4), "var_mean": num(f.var_mean, 4),
                             "results": {r.party: num(r.pct) for r in gd.itertuples()}})
            out["deciles"].setdefault(eid, {})[var] = rows
    return out


# ---------------------------------------------------------------------------- mapas
def _map_level(ctx: Context, level: str, nd: int) -> dict:
    scopes = ("total", "resident") if level == "prov_code" else ("resident", "total")
    wides = {e: ctx.wide(e, level, scopes=scopes) for e in ELECTIONS}
    wides = {e: w for e, w in wides.items() if w is not None}
    socio = ctx.socio(level)
    feats = {}
    if not wides:
        return {"parties": MAP_PARTIES, "features": feats}
    codes = sorted(set().union(*[set(w.index) for w in wides.values()]))
    shares = {e: valid_shares(w) for e, w in wides.items()}
    winners = {e: w[[c for c in w.columns if c.startswith("v_")]].idxmax(axis=1).str[2:] for e, w in wides.items()}
    name_col = "prov_name" if level == "prov_code" else "mun_name"
    for code in codes:
        f = {}
        for e, w in wides.items():
            yr = e[:4]
            if code not in w.index:
                continue
            row = w.loc[code]
            if name_col in w.columns and "name" not in f:
                f["name"] = str(row[name_col])
            for c in ("prov_code", "ccaa_code"):
                if c in w.columns and c != level:
                    f[c] = str(row[c])
            f[f"winner_{yr}"] = winners[e][code] if row["validos"] > 0 else None
            f[f"pct_{yr}"] = [pct(shares[e].at[code, p], nd) for p in MAP_PARTIES]
            f[f"participacion_{yr}"] = pct(shares[e].at[code, "PARTICIPACION"], nd)
            f[f"censo_{yr}"] = int(row["censo"])
        if "pct_2023" in f and "pct_2026" in f:
            f["delta_pp"] = [None if a is None or b is None else round(b - a, nd)
                             for a, b in zip(f["pct_2023"], f["pct_2026"])]
            if f["participacion_2023"] is not None and f["participacion_2026"] is not None:
                f["participacion_delta_pp"] = round(f["participacion_2026"] - f["participacion_2023"], nd)
        if socio is not None and code in socio.index:
            s = socio.loc[code]
            f["renta_media"] = num(s.get("renta_neta_media_persona"), 0)
            f["edad_media"] = num(s.get("edad_media"), 1)
            f["paro_pct"] = pct(s.get("tasa_paro_registrado"), 1)
            f["alquiler_pct"] = pct(s.get("pct_viviendas_alquiler"), 1)
            f["delta_renta_5y_pct"] = num(s.get("delta_renta_5y_pct"), 1)
        feats[code] = f
    status = {e: str(w["data_status"].iat[0]) for e, w in wides.items()}
    scope = {e: str(w["vote_scope"].iat[0]) for e, w in wides.items()}
    return {"epistemic_level": "observed", "level": level, "parties": MAP_PARTIES, "data_status": status,
            "vote_scope": scope, "pct_base": "% sobre votos válidos; arrays alineados con 'parties'",
            "features": feats}


# ---------------------------------------------------------------------------- manifest
METHODOLOGY = {
    "duncan_davis": "Cotas exactas L=max(0,(T-(1-X))/X), U=min(1,T/X) por unidad; agregado ponderado por N*X. "
                    "Contienen siempre el valor verdadero.",
    "rxc": "Mínimos cuadrados ponderados por censo con filas en el simplex y cajas Duncan-Davis (ADMM con "
           "proyección exacta sobre matrices de Gram), raking IPF exacto por unidad a los márgenes "
           "observados y bootstrap por bloques provinciales (IC 95 % percentil). Regularización ridge hacia "
           "la media nacional elegida por validación cruzada dejando fuera provincias enteras. En perfiles "
           "de edad y estudios se sube hasta que ningún grupo vota a un partido por debajo del 20 % de su "
           "tasa media (supuesto de plausibilidad contra el colapso a 0 %/100 % por colinealidad y efectos "
           "de contexto); en transferencias no se aplica.",
    "extremes": "Top 1 % y 5 % de unidades por variable; voto real agregado sobre válidos.",
    "shap": "WLS estandarizado con efectos fijos de CCAA + HistGradientBoosting con CV agrupada por provincia y "
            "SHAP TreeExplainer sobre muestra estratificada por provincia.",
    "stratified": "Mismo RxC + cotas dentro de cada CCAA, tipo de entorno y CCAA x entorno con >= 30 unidades.",
    "archetypes": "KMeans estandarizado (k entre 12 y 14 por silueta, semilla fija) sobre variables reales; "
                  "voto observado.",
    "mesas": "Chi-cuadrado conjunto (voto + participación) de cada mesa frente al resto de su sección, en sigmas "
             "equivalentes; anomalía si > 2.5 (falsa alarma ~1,2 % por mesa).",
    "split_ticket": "Congreso (% sobre candidaturas) vs Senado (candidato más votado de cada familia, normalizado); "
                    "índice = 0.5 * suma de diferencias absolutas.",
    "categorias_censo": "En matrices sobre censo, OTROS incluye otros partidos, blanco y nulo; ABSTENCION = censo - votantes.",
}
LIMITATIONS = [
    "Inferencia ecológica: las estimaciones RxC asumen pautas comunes entre unidades; el IC bootstrap mide la "
    "variabilidad territorial, no el sesgo de agregación. Solo las cotas Duncan-Davis son garantía matemática.",
    "Edad y estudios varían poco entre secciones (2-4 pp): los datos agregados no separan el efecto del grupo del "
    "efecto del barrio. Los perfiles regularizados tienden hacia la media nacional; léanse como orden de magnitud.",
    "La proporción de grupo X procede de población INE (residentes), no del censo electoral: incluye extranjeros "
    "no votantes y excluye CERA.",
    "Las transferencias 2023->2026 usan proporciones sobre cada censo; altas, bajas y cambios de residencia no se "
    "observan individualmente.",
    "El paro registrado es municipal: en análisis por sección todas las secciones del municipio comparten valor.",
    "Resultados 2026 provisionales mientras data_status='provisional'; el pipeline se re-ejecuta al publicarse los definitivos.",
    "0 encuestas, 0 CIS: variables sin registro censal o sin varianza territorial no se estiman.",
]


def build_all(ctx: Context, site_dir: Path, results: dict, granularity: dict, extra_manifest: dict,
              extra_payloads: dict | None = None) -> dict:
    """Escribe los JSON. Rutas con '/' (secciones_data/, mesas/) son de carga diferida por provincia
    y se contabilizan aparte del presupuesto del sitio."""
    site_dir = Path(site_dir)
    sizes = {}
    payloads = {
        "overview.json": build_overview(ctx, granularity),
        "profiles.json": build_profiles(results["profiles"], results["bounds"], granularity),
        "transfers.json": build_transfers(ctx, results["transfers"], granularity),
        "extremes.json": build_extremes(results["extremes"], granularity),
        "shap.json": build_shap(results["shap"], results["deciles"], granularity),
        "map_provincias.json": _map_level(ctx, "prov_code", 2),
        "map_municipios.json": _map_level(ctx, "cumun", 1),
        "profiles_stratified.json": build_profiles_stratified(results["stratified"], results.get("strata_skipped", [])),
        "archetypes.json": build_archetypes(results["archetypes"], results.get("archetype_meta", {})),
        **(extra_payloads or {}),
    }
    generated = datetime.now(timezone.utc).isoformat(timespec="seconds")
    for name, obj in payloads.items():
        obj["generated_at"] = generated
        sizes[name] = write_json(site_dir / name, obj)
    total = sum(v for k, v in sizes.items() if "/" not in k)
    lazy = {}
    for k, v in sizes.items():
        if "/" in k:
            d = lazy.setdefault(k.split("/")[0] + "/", {"files": 0, "bytes": 0})
            d["files"] += 1
            d["bytes"] += v
    manifest = {
        "generated_at": generated,
        "data_status": {e: ctx.data_status(e) for e in ELECTIONS},
        "granularity": granularity,
        "methodology": METHODOLOGY,
        "limitations": LIMITATIONS,
        "not_identifiable": rx.NOT_IDENTIFIABLE,
        "missing_inputs": ctx.missing,
        "warnings": ctx.warnings + ([f"site_data supera {SITE_BUDGET_BYTES} bytes"] if total > SITE_BUDGET_BYTES else []),
        "upstream_manifests": ctx.upstream,
        "outputs": {k: {"bytes": v} for k, v in sizes.items() if "/" not in k},
        "lazy_outputs": lazy,
        "total_bytes": total,
        "lazy_bytes": sum(d["bytes"] for d in lazy.values()),
        **extra_manifest,
    }
    sizes["manifest.json"] = write_json(site_dir / "manifest.json", manifest)
    return manifest

