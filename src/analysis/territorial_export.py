"""Salto 4: exportacion por provincia (secciones y mesas) y voto dividido Congreso vs Senado.

Todo es dato observado. Devuelve {ruta relativa en site_data: objeto JSON} + Parquet; los escribe
build_site_data para contabilizar tamanos.
- secciones_data/{prov}.json: resultados 2023/2026 + socioeconomia + arquetipo por cusec, para
  cruzar con web/site_data/geo/secciones/{prov}.geojson (propiedad "cusec").
- mesas/{prov}.json: escrutinio por mesa (Congreso) y anomalia intra-seccion: contraste conjunto
  (chi-cuadrado) de cada mesa frente al resto de mesas de su seccion, en sigmas; > Z_ANOMALY.
  Las mesas se reparten por apellido, asi que una anomalia es estadistica, no fraude.
- split_ticket.json: Congreso vs Senado. En el Senado cada elector marca hasta 3 candidatos; se usa el
  candidato mas votado de cada familia, normalizado para que las familias sumen 100; en el Congreso,
  % sobre votos a candidaturas (sin blanco). Indice = 0.5 *
  sum |Senado - Congreso| (disimilitud, en puntos): indicador aproximado del voto dividido.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from scipy.stats import chi2, norm

from analysis.data import CHAMBERS, E26, ELECTIONS, PARTIES, Context, valid_shares

SITE_PARTIES = PARTIES + ["SUMAR_PODEMOS", "OTROS"]
SPLIT_PARTIES = PARTIES + ["OTROS"]
Z_ANOMALY = 2.5
MIN_MESA_VOTES = 30
TOP_SPLIT_SECTIONS = 200
MIN_SPLIT_CENSO = 200


def _r(x, nd: int = 1):
    return None if x is None or not np.isfinite(x) else round(float(x), nd)


def _pct_list(row: pd.Series, nd: int = 1) -> list:
    return [_r(row[p] * 100, nd) for p in SITE_PARTIES]


# ---------------------------------------------------------------------------- secciones
def secciones_data(ctx: Context, archetype_units: pd.DataFrame, split_cusec: dict) -> tuple[dict, dict]:
    wides = {e: ctx.wide(e, "cusec") for e in ELECTIONS}
    wides = {e: w for e, w in wides.items() if w is not None}
    if not wides:
        return {}, {"available": False, "reason": "sin resultados por sección censal"}
    shares = {e: valid_shares(w) for e, w in wides.items()}
    winners = {e: w[[c for c in w.columns if c.startswith("v_")]].idxmax(axis=1).str[2:] for e, w in wides.items()}
    socio = ctx.socio("cusec")
    arch = {}
    if not archetype_units.empty and archetype_units["unit"].iat[0] == "cusec":
        arch = dict(zip(archetype_units["unit_code"], archetype_units["archetype_id"]))
    codes = sorted(set().union(*[set(w.index) for w in wides.values()]))
    files: dict[str, dict] = {}
    for code in codes:
        f = {}
        for e, w in wides.items():
            yr = e[:4]
            if code not in w.index:
                continue
            row = w.loc[code]
            f.setdefault("cumun", str(row["cumun"]) if "cumun" in w.columns else code[:5])
            f[f"censo_{yr}"] = int(row["censo"])
            f[f"winner_{yr}"] = winners[e][code] if row["validos"] > 0 else None
            f[f"pct_{yr}"] = _pct_list(shares[e].loc[code])
            f[f"participacion_{yr}"] = _r(shares[e].at[code, "PARTICIPACION"] * 100)
            if code in split_cusec.get(e, {}):
                f[f"split_index_{yr}"] = split_cusec[e][code]
        if "pct_2023" in f and "pct_2026" in f:
            f["delta_pp"] = [None if a is None or b is None else round(b - a, 1) for a, b in zip(f["pct_2023"], f["pct_2026"])]
        if socio is not None and code in socio.index:
            s = socio.loc[code]
            f["renta_media"] = _r(s.get("renta_neta_media_persona", np.nan), 0)
            f["edad_media"] = _r(s.get("edad_media", np.nan))
            for k, c in (("pct_65_plus", "pct_65_plus"), ("alquiler_pct", "pct_viviendas_alquiler"),
                         ("extranjeros_pct", "pct_extranjeros"), ("estudios_sup_pct", "pct_estudios_superiores")):
                f[k] = _r(s.get(c, np.nan) * 100)
            f["tipo_entorno"] = s.get("tipo_entorno") if isinstance(s.get("tipo_entorno"), str) else None
        if code in arch:
            f["archetype"] = arch[code]
        prov = code[:2]
        files.setdefault(prov, {"prov_code": prov, "level": "cusec", "parties": SITE_PARTIES,
                                "pct_base": "% sobre válidos; arrays alineados con 'parties'",
                                "geojson": f"geo/secciones/{prov}.geojson", "epistemic_level": "observed",
                                "elections": sorted(wides), "features": {}})["features"][code] = f
    payloads = {f"secciones_data/{p}.json": obj for p, obj in files.items()}
    index = {"path": "secciones_data/{prov_code}.json", "elections": sorted(wides),
             "provincias": [{"prov_code": p, "n_secciones": len(o["features"])} for p, o in sorted(files.items())],
             "note": None if E26 in wides else "2026 sin datos por sección todavía; ver map_municipios.json"}
    payloads["secciones_data/index.json"] = index
    return payloads, {"available": True, "n_provincias": len(files), "n_secciones": len(codes),
                      "elections": sorted(wides)}


# ---------------------------------------------------------------------------- mesas
def _read_mesas(ctx: Context) -> pd.DataFrame | None:
    path = ctx.processed_dir / "electoral" / "results_mesa.parquet"
    if not path.exists():
        return None
    names = set(pq.read_schema(path).names)
    cols = [c for c in ("election_id", "chamber", "vote_scope", "data_status", "prov_code", "cusec", "mesa_code",
                        "censo", "votantes", "validos", "blancos", "nulos", "party_family", "votos") if c in names]
    filters = [("chamber", "==", "congreso")] if "chamber" in names else None
    df = pd.read_parquet(path, columns=cols, filters=filters)
    for c, wd in (("prov_code", 2), ("cusec", 10)):
        df[c] = df[c].astype("string").str.zfill(wd)
    return df


def _mesa_stats(m: pd.DataFrame, cats: list[str], ref: pd.Series) -> pd.DataFrame:
    """z_global (chi-cuadrado conjunto en sigmas) y z por metrica de cada mesa frente a sus hermanas de
    referencia (ref=True), sin contarse a si misma."""
    g = m["cusec"]
    M = m[cats].astype(float).clip(lower=0)
    S = M.mul(ref, axis=0).groupby(g).transform("sum") - M.mul(ref, axis=0)
    nm, ns = M.sum(axis=1), S.sum(axis=1)
    P = (M + S).div(nm + ns, axis=0)
    with np.errstate(divide="ignore", invalid="ignore"):
        Em, Es = P.mul(nm, axis=0), P.mul(ns, axis=0)
        chi = (((M - Em) ** 2 / Em).where(P > 0, 0) + ((S - Es) ** 2 / Es).where(P > 0, 0)).sum(axis=1)
    dof = (P > 0).sum(axis=1) - 1
    zs = {}
    for c in cats:
        pm, ps, pp = M[c] / nm.where(nm > 0), S[c] / ns.where(ns > 0), P[c]
        zs[c[2:]] = (pm - ps) / np.sqrt(pp * (1 - pp) * (1 / nm.where(nm > 0) + 1 / ns.where(ns > 0))).where(pp > 0)
    vot, cen = m["votantes"].astype(float), m["censo"].astype(float)
    vot_s = (vot * ref).groupby(g).transform("sum") - vot * ref
    cen_s = (cen * ref).groupby(g).transform("sum") - cen * ref
    pp = (vot + vot_s) / (cen + cen_s).where((cen + cen_s) > 0)
    zp = (vot / cen.where(cen > 0) - vot_s / cen_s.where(cen_s > 0)) / np.sqrt(
        pp * (1 - pp) * (1 / cen.where(cen > 0) + 1 / cen_s.where(cen_s > 0))).where((pp > 0) & (pp < 1))
    zs["PARTICIPACION"] = zp
    ok = (nm >= MIN_MESA_VOTES) & (ns >= MIN_MESA_VOTES)
    pval = chi2.sf(chi + zp.fillna(0) ** 2, (dof + zp.notna()).clip(lower=1))
    Z = pd.DataFrame(zs).where(ok)
    out = pd.DataFrame(index=m.index)
    out["z_global"] = pd.Series(norm.isf(pval / 2), index=m.index).clip(upper=99).where(ok & (dof >= 1))
    absz = Z.abs()
    out["z_max"] = absz.max(axis=1)
    out["z_metric"] = absz.fillna(-1).idxmax(axis=1).where(out["z_max"].notna())
    out["z_signed"] = [Z.at[i, c] if isinstance(c, str) else np.nan for i, c in zip(Z.index, out["z_metric"])]
    return out


def mesa_anomalies(m: pd.DataFrame) -> pd.DataFrame:
    """m: una fila por mesa con cusec, censo, votantes, validos y v_<PARTIDO> (incl. v_OTROS).

    Contraste conjunto mesa vs resto de mesas de su seccion: chi-cuadrado de homogeneidad del reparto de
    votos validos (partidos + OTROS) mas el z^2 de la participacion, expresado como sigma equivalente
    (z_global); anomaly = z_global > Z_ANOMALY (falsa alarma ~1,2 % por mesa). Recorte iterativo: en cada
    seccion se marca la peor mesa, se saca de la referencia de sus hermanas y se recalcula, para que una
    mesa anomala no contamine a las sanas. Con solo 2 mesas no se puede saber cual de las dos se desvia:
    se marcan ambas con anomaly_ambiguous=True. z_metric/z_signed: metrica que mas se desvia.
    """
    cats = [f"v_{p}" for p in PARTIES + ["OTROS"] if f"v_{p}" in m.columns]
    flagged = pd.Series(False, index=m.index)
    ambiguous = pd.Series(False, index=m.index)
    for _ in range(10):
        st = _mesa_stats(m, cats, ~flagged)
        cand = st["z_global"].where(~flagged & (st["z_global"] > Z_ANOMALY))
        if cand.isna().all():
            break
        n_left = (~flagged).groupby(m["cusec"]).transform("sum")
        worst = cand.groupby(m["cusec"]).transform("max")
        new = cand.notna() & (cand == worst)
        pair = new & (n_left <= 2)
        ambiguous |= pair | (pair.groupby(m["cusec"]).transform("any") & ~flagged & (n_left <= 2))
        flagged |= new | ambiguous
    st = _mesa_stats(m, cats, ~flagged)
    out = m.copy()
    for c in st.columns:
        out[c] = st[c]
    out["anomaly"] = flagged
    out["anomaly_ambiguous"] = ambiguous
    return out


def mesas(ctx: Context) -> tuple[dict, pd.DataFrame, dict]:
    df = _read_mesas(ctx)
    if df is None or df.empty:
        return {}, pd.DataFrame(), {"available": False, "reason": "results_mesa.parquet no disponible"}
    frames = []
    for eid, d in df.groupby("election_id"):
        if "vote_scope" in d.columns and (d["vote_scope"] == "resident").any():
            d = d[d["vote_scope"] == "resident"]
        base = d.drop_duplicates("mesa_code").set_index("mesa_code")[
            ["prov_code", "cusec", "censo", "votantes", "validos", "blancos", "nulos"]]
        votes = d.pivot_table(index="mesa_code", columns="party_family", values="votos", aggfunc="sum", fill_value=0)
        votes.columns = [f"v_{c}" for c in votes.columns]
        m = base.join(votes).fillna(0)
        m["v_OTROS"] = m["validos"] - m["blancos"] - m[[f"v_{p}" for p in PARTIES if f"v_{p}" in m.columns]].sum(axis=1)
        for p in PARTIES:
            if f"v_{p}" not in m.columns:
                m[f"v_{p}"] = 0
        frames.append(mesa_anomalies(m).assign(election_id=eid))
    allm = pd.concat(frames).reset_index().rename(columns={"index": "mesa_code"})
    vote_cols = [f"v_{p}" for p in PARTIES + ["OTROS"]]
    columns = ["mesa_code", "cusec", "censo", "votantes", "validos", "blancos", "nulos", *vote_cols,
               "z_global", "z_metric", "z_signed", "anomaly", "anomaly_ambiguous"]
    payloads = {}
    for prov, g in allm.groupby("prov_code"):
        els = {}
        for eid, ge in g.groupby("election_id"):
            rows = []
            for r in ge.sort_values("mesa_code").itertuples(index=False):
                rows.append([r.mesa_code, r.cusec, *(int(getattr(r, c)) for c in columns[2:7]),
                             *(int(getattr(r, c)) for c in vote_cols), _r(r.z_global, 2),
                             r.z_metric if isinstance(r.z_metric, str) else None, _r(r.z_signed, 2), bool(r.anomaly),
                             bool(r.anomaly_ambiguous)])
            els[eid] = {"n_mesas": len(rows), "n_anomalias": int(ge["anomaly"].sum()), "rows": rows}
        payloads[f"mesas/{prov}.json"] = {
            "prov_code": prov, "epistemic_level": "observed", "chamber": "congreso",
            "columns": [c[2:] if c.startswith("v_") else c for c in columns], "vote_columns": PARTIES + ["OTROS"],
            "anomaly_rule": f"z_global > {Z_ANOMALY}: chi-cuadrado conjunto (reparto de votos válidos + "
                            f"participación) de la mesa frente al resto de mesas de su sección, expresado en sigmas; "
                            f"z_metric/z_signed = métrica que más se desvía; mínimo {MIN_MESA_VOTES} votos",
            "warning": "Las mesas se asignan por orden alfabético de apellidos: una anomalía es una rareza "
                       "estadística, no un indicio de fraude.",
            "elections": els}
    payloads["mesas/index.json"] = {"path": "mesas/{prov_code}.json",
                                    "provincias": sorted(allm["prov_code"].unique().tolist())}
    meta = {"available": True, "n_mesas": int(len(allm)), "n_anomalias": int(allm["anomaly"].sum()),
            "z_threshold": Z_ANOMALY}
    return payloads, allm, meta


# ---------------------------------------------------------------------------- Congreso vs Senado
def _split_shares(w: pd.DataFrame, chamber: str) -> pd.DataFrame:
    vcols = [c for c in w.columns if c.startswith("v_")]
    v = w[vcols].astype(float)
    v.columns = [c[2:] for c in vcols]
    out = pd.DataFrame({p: v[p] if p in v.columns else 0.0 for p in PARTIES}, index=w.index)
    if chamber == "congreso":  # votos a candidaturas (sin blanco) para comparar con el Senado
        den = (w["validos"] - w["blancos"]).astype(float)
        out["OTROS"] = (den - out.sum(axis=1)).clip(lower=0)
    else:
        den = v.sum(axis=1)
        out["OTROS"] = v[[c for c in v.columns if c not in PARTIES]].sum(axis=1)
    return out.div(den.where(den > 0), axis=0)


def split_level(ctx: Context, eid: str, level: str) -> pd.DataFrame | None:
    con, sen = ctx.wide(eid, level, chamber="congreso"), ctx.wide(eid, level, chamber="senado")
    if con is None or sen is None:
        return None
    idx = con.index.intersection(sen.index)
    if not len(idx):
        return None
    c, s = _split_shares(con.loc[idx], "congreso"), _split_shares(sen.loc[idx], "senado")
    diff = (s - c) * 100
    out = pd.DataFrame({"split_index": 0.5 * diff.abs().sum(axis=1), "censo": con.loc[idx, "censo"]})
    for p in SPLIT_PARTIES:
        out[f"con_{p}"], out[f"sen_{p}"], out[f"diff_{p}"] = c[p] * 100, s[p] * 100, diff[p]
    name_col = {"prov_code": "prov_name", "cumun": "mun_name"}.get(level)
    if name_col and name_col in con.columns:
        out["name"] = con.loc[idx, name_col].astype(str)
    return out


def split_ticket(ctx: Context) -> tuple[dict, pd.DataFrame, dict, dict]:
    """Devuelve (payload, parquet, meta, {eid: {cusec: indice}} para secciones_data)."""
    payload = {"epistemic_level": "observed", "parties": SPLIT_PARTIES, "elections": {},
               "method": __doc__.split("- split_ticket.json:")[1].strip()}
    frames, per_cusec = [], {}
    for eid in ELECTIONS:
        levels = {lv: split_level(ctx, eid, lv) for lv in ("prov_code", "cumun", "cusec")}
        levels = {lv: d for lv, d in levels.items() if d is not None}
        if not levels:
            continue
        el = {}
        con_n = ctx.wide(eid, "prov_code", scopes=("resident", "total"), chamber="congreso")
        sen_n = ctx.wide(eid, "prov_code", scopes=("resident", "total"), chamber="senado")
        if con_n is not None and sen_n is not None:
            idx = con_n.index.intersection(sen_n.index)
            c = _split_shares(con_n.loc[idx].sum(numeric_only=True).to_frame().T, "congreso").iloc[0]
            s = _split_shares(sen_n.loc[idx].sum(numeric_only=True).to_frame().T, "senado").iloc[0]
            d = (s - c) * 100
            el["national"] = {"con_pct": [_r(c[p] * 100, 2) for p in SPLIT_PARTIES],
                              "sen_pct": [_r(s[p] * 100, 2) for p in SPLIT_PARTIES],
                              "diff_pp": [_r(d[p], 2) for p in SPLIT_PARTIES], "split_index": _r(0.5 * d.abs().sum(), 2)}
        for lv, key, nd in (("prov_code", "provincias", 2), ("cumun", "municipios", 1)):
            if lv in levels:
                el[key] = {code: {"name": r.get("name"), "split_index": _r(r["split_index"], nd),
                                  "diff_pp": [_r(r[f"diff_{p}"], nd) for p in SPLIT_PARTIES]}
                           for code, r in levels[lv].iterrows()}
        if "cusec" in levels:
            sc = levels["cusec"]
            per_cusec[eid] = sc["split_index"].round(1).to_dict()
            top = sc[sc["censo"] >= MIN_SPLIT_CENSO].sort_values("split_index", ascending=False).head(TOP_SPLIT_SECTIONS)
            el["secciones_top"] = [{"cusec": code, "split_index": _r(r["split_index"]), "censo": int(r["censo"]),
                                    "diff_pp": [_r(r[f"diff_{p}"]) for p in SPLIT_PARTIES]} for code, r in top.iterrows()]
        el["levels"] = sorted(levels)
        payload["elections"][eid] = el
        for lv, d in levels.items():
            frames.append(d.drop(columns=["name"], errors="ignore").reset_index(names="code").assign(
                election_id=eid, level=lv))
    meta = {"available": bool(payload["elections"]), "chambers": list(CHAMBERS),
            "elections": sorted(payload["elections"])}
    if not payload["elections"]:
        meta["reason"] = "sin resultados del Senado comparables"
    df = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
    if len(df):
        df["epistemic_level"] = "observed"
    return payload, df, meta, per_cusec

