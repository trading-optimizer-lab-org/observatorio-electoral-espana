"""Tests del Agente 4 con datos sinteticos controlados (matriz individual verdadera conocida).

Los datos sinteticos solo existen dentro de los tests; el pipeline real solo lee data/processed/.
"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

from analysis import duncan_davis as dd
from analysis import ecological_rxc as rx
from analysis import multivariable_shap as ms
from analysis import run as runner
from analysis import territorial_export as te
from analysis.data import CATEGORIES, E23, E26, PARTIES

AGES = ["18-29", "30-44", "45-64", "65+"]
N_PROV, N_MUN, N_SEC = 8, 5, 20  # 800 secciones
ENTORNO_BY_MUN = ["urbano", "urbano", "intermedio", "intermedio", "rural"]
ANOMALY_MESA = "0100101001A"  # mesa con 40 % del voto PP desviado a VOX en 2023
SENATE_SHIFT = 0.3  # en el Senado el 30 % de los votantes de SUMAR elige al candidato del PSOE


K = len(CATEGORIES)  # 13: PP PSOE VOX SUMAR FA PODEMOS SALF ERC JUNTS BILDU PNV OTROS ABST
NEW_2026 = ["FRENTE_AMPLIO", "SALF"]  # no concurren en 2023
FA, SALF = CATEGORIES.index("FRENTE_AMPLIO"), CATEGORIES.index("SALF")
ACTIVE_23 = [i for i, c in enumerate(CATEGORIES) if c not in NEW_2026]


def _true_age_matrix() -> np.ndarray:
    m = np.array([
        # PP  PSOE VOX SUMAR FA POD SALF ERC JUNTS BILDU PNV OTROS ABST
        [12, 14, 16, 12, 0, 1, 0, 2, 1, 1, 1, 5, 35],
        [22, 20, 14, 10, 0, 1, 0, 2, 2, 1, 1, 4, 23],
        [30, 26, 11, 7, 0, 1, 0, 2, 2, 1, 1, 3, 16],
        [38, 32, 5, 3, 0, 0.5, 0, 1.5, 1.5, 0.5, 0.5, 2.5, 15],
    ], dtype=float)
    return m / m.sum(axis=1, keepdims=True)


def _true_transfer_matrix() -> np.ndarray:
    t = np.full((K, K), 0.01)
    np.fill_diagonal(t, 0.75)
    t[3, 5] = 0.15  # SUMAR -> PODEMOS (PODEMOS no concurre en 2023 dentro de SUMAR)
    t[0, 2] = 0.08  # PP -> VOX
    t[3, FA] = 0.30  # SUMAR -> FRENTE_AMPLIO (partido nuevo en 2026)
    t[1, FA] = 0.05  # PSOE -> FRENTE_AMPLIO
    t[2, SALF] = 0.12  # VOX -> SALF
    t[K - 1, K - 1] = 0.85
    return t / t.sum(axis=1, keepdims=True)


def make_world(seed: int = 7) -> dict:
    """Electorado por seccion, voto individual 2023 por edad y transicion individual 2023->2026."""
    rng = np.random.default_rng(seed)
    P_age, P_tr = _true_age_matrix(), _true_transfer_matrix()
    recs, truth_age, truth_tr = [], np.zeros((4, K)), np.zeros((K, K))
    for p in range(N_PROV):
        prov = f"{p + 1:02d}"
        ccaa = f"{p // 3 + 1:02d}"
        for m in range(N_MUN):
            cumun = f"{prov}{m + 1:03d}"
            renta_mun = rng.normal(13000, 3000)
            for s in range(N_SEC):
                cusec = f"{cumun}01{s + 1:03d}"
                old = rng.beta(2, 5)
                shares = rng.dirichlet(np.array([3, 4, 5, 2]) * (1 + 3 * np.array([1 - old, 1 - old, 0.5, old])) * 2)
                N = int(rng.integers(500, 1500))
                ng = rng.multinomial(N, shares)
                v23 = np.zeros(K, int)
                for g in range(4):
                    cg = rng.multinomial(ng[g], P_age[g])
                    truth_age[g] += cg
                    v23 += cg
                v26 = np.zeros(K, int)
                for a in range(K):
                    ca = rng.multinomial(v23[a], P_tr[a])
                    truth_tr[a] += ca
                    v26 += ca
                recs.append({"prov_code": prov, "ccaa_code": ccaa, "cumun": cumun, "cusec": cusec, "N": N,
                             "ng": ng, "v23": v23, "v26": v26, "renta": renta_mun * (1.4 - old) + rng.normal(0, 800),
                             "old": old})
    return {"recs": recs, "truth_age": truth_age, "truth_tr": truth_tr}


def _long_rows(rec: dict, eid: str, counts: np.ndarray, status: str, chamber: str = "congreso",
               mesa: str | None = None, censo: int | None = None) -> list[dict]:
    censo = int(rec["N"]) if censo is None else censo
    abst = int(counts[-1])
    votantes = censo - abst
    otros = int(counts[-2])
    blancos = otros // 4
    nulos = otros // 8
    base = {"election_id": eid, "chamber": chamber, "data_status": status, "vote_scope": "resident",
            "ccaa_code": rec["ccaa_code"], "prov_code": rec["prov_code"], "cumun": rec["cumun"],
            "dist_code": rec["cusec"][:7], "cusec": rec["cusec"], "censo": censo, "votantes": votantes,
            "validos": votantes - nulos, "blancos": blancos, "nulos": nulos, "candidate_id": None}
    if mesa:
        base["mesa_code"] = mesa
    votes = {p: int(counts[i]) for i, p in enumerate(PARTIES) if not (eid == E23 and p in NEW_2026)}
    votes["OTROS"] = otros - blancos - nulos
    if chamber == "congreso":
        rows = [{**base, "party_raw": p, "party_family": p, "votos": v} for p, v in votes.items()]
        rows[-1]["party_raw"] = "PACMA"
        return rows
    best = dict(votes)
    best["PSOE"] = votes["PSOE"] + int(round(SENATE_SHIFT * votes["SUMAR"]))
    best["SUMAR"] = int(round((1 - SENATE_SHIFT) * votes["SUMAR"]))
    rows = []
    for p, v in best.items():
        for k, f in ((1, 1.0), (2, 0.9)):
            rows.append({**base, "party_raw": p, "party_family": p, "candidate_id": f"{p}-{k}", "votos": int(v * f)})
    return rows


def _agg(df: pd.DataFrame, key: str, fine: str, extra: list[str]) -> pd.DataFrame:
    tot = df.drop_duplicates(["election_id", fine]).groupby(["election_id", key])[
        ["censo", "votantes", "validos", "blancos", "nulos"]].sum().reset_index()
    votes = df.groupby(["election_id", key, "party_raw", "party_family", "candidate_id"],
                       dropna=False)["votos"].sum().reset_index()
    meta = df.drop_duplicates(["election_id", key])[["election_id", key] + extra]
    out = votes.merge(tot, on=["election_id", key]).merge(meta, on=["election_id", key])
    out["chamber"] = df["chamber"].iat[0]
    out["data_status"] = df["data_status"].iat[0]
    out["vote_scope"] = "resident"
    return out


def write_world(world: dict, root, sec_2026: bool = True) -> None:
    rng = np.random.default_rng(1)
    el = root / "electoral"
    so = root / "socioeconomic"
    ge = root / "geo"
    for d in (el, so, ge):
        d.mkdir(parents=True, exist_ok=True)
    rows, mesa_rows = [], []
    for r in world["recs"]:
        for eid, key, status in ((E23, "v23", "definitive"), (E26, "v26", "provisional")):
            for chamber in ("congreso", "senado"):
                rows += _long_rows(r, eid, r[key], status, chamber)
            mesa_rows += _mesa_rows(r, eid, r[key], status, rng)
    sec = pd.DataFrame(rows)
    groups = [g for _, g in sec.groupby(["election_id", "chamber"])]
    mun = pd.concat([_agg(g, "cumun", "cusec", ["ccaa_code", "prov_code"]) for g in groups])
    mun["mun_name"] = "Municipio " + mun["cumun"]
    prov = pd.concat([_agg(g, "prov_code", "cusec", ["ccaa_code"]) for g in groups])
    prov["prov_name"] = "Provincia " + prov["prov_code"]
    prov["escanos_oficiales"] = 0
    if not sec_2026:
        sec = sec[sec["election_id"] == E23]
    sec.to_parquet(el / "results_seccion.parquet")
    pd.DataFrame(mesa_rows).to_parquet(el / "results_mesa.parquet")
    mun.to_parquet(el / "results_municipio.parquet")
    prov.to_parquet(el / "results_provincia.parquet")
    names = {"PSOE": "PARTIT DELS SOCIALISTES DE CATALUNYA (PSC-PSOE)", "FRENTE_AMPLIO": "ARAMÉS-FRONT AMPLI",
             "SUMAR": "SUMAR MÉS"}
    pd.DataFrame({"party_raw": PARTIES + ["PACMA"], "party_family": PARTIES + ["OTROS"],
                  "party_name": [names.get(p, p) for p in PARTIES] + ["Otros"],
                  "color_hex": ["#B8D856" if p == "FRENTE_AMPLIO" else "#123456" for p in PARTIES] + ["#123456"]}
                 ).to_parquet(el / "party_mapping.parquet")

    demo, renta, geo = [], [], []
    for r in world["recs"]:
        adult = 0.82
        sh = r["ng"] / r["ng"].sum()
        p80 = sh[3] * 0.3
        demo.append({"cusec": r["cusec"], "cumun": r["cumun"], "prov_code": r["prov_code"], "year": 2023,
                     "poblacion_total": int(r["N"] / adult * 1.1), "edad_media": 35 + 20 * r["old"],
                     "pct_18_29": 100 * adult * sh[0], "pct_30_44": 100 * adult * sh[1],
                     "pct_45_64": 100 * adult * sh[2], "pct_65_79": 100 * adult * (sh[3] - p80),
                     "pct_80_plus": 100 * adult * p80, "pct_65_plus": 100 * adult * sh[3], "pct_mujeres": 51.0,
                     "pct_extranjeros": rng.uniform(1, 25), "pct_nacidos_extranjero": rng.uniform(2, 30),
                     "pct_estudios_superiores": rng.uniform(10, 60), "pct_sin_estudios_primaria": rng.uniform(1, 15),
                     "delta_extranjeros_5y_pp": rng.normal(1, 2), "pct_viviendas_alquiler": rng.uniform(5, 50),
                     "pct_viviendas_propiedad": rng.uniform(40, 90), "tamano_medio_hogar": rng.uniform(1.8, 3.2),
                     "pct_hogares_unipersonales": rng.uniform(15, 40)})
        renta.append({"cusec": r["cusec"], "cumun": r["cumun"], "prov_code": r["prov_code"], "year": 2023,
                      "renta_neta_media_persona": r["renta"], "renta_neta_media_hogar": r["renta"] * 2.5,
                      "renta_mediana_uc": r["renta"] * 1.3, "gini": rng.uniform(25, 40), "p80_p20": rng.uniform(2, 4),
                      "pct_ingresos_pensiones": 10 + 40 * r["old"], "pct_ingresos_salarios": 60.0,
                      "pct_ingresos_desempleo": 3.0, "tasa_pobreza_60": rng.uniform(5, 30),
                      "delta_renta_5y_pct": rng.normal(12, 6)})
        geo.append({"cusec": r["cusec"], "cumun": r["cumun"], "prov_code": r["prov_code"],
                    "area_km2": rng.lognormal(0, 2), "lat": 36 + int(r["prov_code"]) * 0.7, "lon": -6 + rng.uniform(0, 8),
                    "tipo_entorno": ENTORNO_BY_MUN[int(r["cumun"][2:]) - 1], "dist_capital_km": rng.uniform(0, 120)})
    pd.DataFrame(demo).to_parquet(so / "ine_demografia_cusec.parquet")
    pd.DataFrame(renta).to_parquet(so / "ine_renta_cusec.parquet")
    pd.DataFrame(geo).to_parquet(ge / "geo_features_cusec.parquet")
    muns = sorted({r["cumun"] for r in world["recs"]})
    pd.DataFrame({"cumun": muns, "prov_code": [m[:2] for m in muns], "year": 2026,
                  "tasa_paro_registrado": rng.uniform(4, 20, len(muns)), "parados_total": 100,
                  "precio_alquiler_m2": rng.uniform(6, 20, len(muns)),
                  "precio_vivienda_m2": rng.uniform(800, 4000, len(muns)),
                  "pct_autonomos_reta": rng.uniform(10, 30, len(muns)),
                  "pct_afiliados_agrario": rng.uniform(0, 25, len(muns))}).to_parquet(so / "empleo_vivienda_mun.parquet")


def _mesa_rows(rec: dict, eid: str, counts: np.ndarray, status: str, rng) -> list[dict]:
    """Reparte el electorado de la seccion en 2-3 mesas al azar (hipotesis nula) y siembra una anomalia."""
    k = 2 + int(rec["cusec"][-1]) % 2
    props = rng.dirichlet(np.full(k, 20.0))
    split = np.array([rng.multinomial(int(c), props) for c in counts]).T  # (k, K)
    rows = []
    for j in range(k):
        c = split[j].copy()
        code = f"{rec['cusec']}{'ABC'[j]}"
        if code == ANOMALY_MESA and eid == E23:
            moved = int(0.4 * c[0])
            c[0] -= moved
            c[2] += moved
        rows += _long_rows(rec, eid, c, status, "congreso", mesa=code, censo=int(c.sum()))
    return rows


@pytest.fixture(scope="module")
def world():
    return make_world()


@pytest.fixture(scope="module")
def site(world, tmp_path_factory):
    root = tmp_path_factory.mktemp("proc")
    site_dir = tmp_path_factory.mktemp("site")
    write_world(world, root)
    ms.HGB_PARAMS["max_iter"] = 40
    ms.CV_FOLDS = 2
    assert runner.main(["--processed-dir", str(root), "--site-dir", str(site_dir), "--n-boot", "20", "--strict"]) == 0
    return root, site_dir


def _arrays(world):
    recs = world["recs"]
    N = np.array([r["N"] for r in recs], float)
    X = np.array([r["ng"] / r["ng"].sum() for r in recs])
    T23 = np.array([r["v23"] / r["N"] for r in recs])
    T26 = np.array([r["v26"] / r["N"] for r in recs])
    prov = np.array([r["prov_code"] for r in recs])
    return N, X, T23, T26, prov


# ---------------------------------------------------------------------------- Duncan-Davis
def test_local_bounds_formula_and_zero_group():
    lo, hi = dd.local_bounds(np.array([0.5, 0.2, 0.0]), np.array([0.6, 0.1, 0.3]))
    assert lo[0] == pytest.approx(0.2) and hi[0] == pytest.approx(1.0)
    assert lo[1] == pytest.approx(0.0) and hi[1] == pytest.approx(0.5)
    assert np.isnan(lo[2]) and np.isnan(hi[2])


def test_duncan_davis_contains_truth_local_and_aggregate(world):
    N, X, T23, _, _ = _arrays(world)
    lo, hi = dd.local_bounds(X[:, :, None], T23[:, None, :])
    assert np.all(lo <= hi + 1e-12)
    P_age = _true_age_matrix()
    truth = world["truth_age"] / world["truth_age"].sum(axis=1, keepdims=True)
    rlo, rhi = dd.rate_bounds(dd.aggregate_arrays(N, X, T23))
    assert np.all(truth >= rlo - 1e-9) and np.all(truth <= rhi + 1e-9)
    assert np.abs(truth - P_age).max() < 0.02


def test_duncan_davis_local_truth_per_unit():
    rng = np.random.default_rng(3)
    n, R, C = 500, 3, 4
    cells = rng.integers(0, 50, (n, R, C)).astype(float)
    N = cells.sum(axis=(1, 2))
    X = cells.sum(axis=2) / N[:, None]
    T = cells.sum(axis=1) / N[:, None]
    p_true = cells / cells.sum(axis=2, keepdims=True)
    lo, hi = dd.local_bounds(X[:, :, None], T[:, None, :])
    ok = ~np.isnan(p_true)
    assert np.all(p_true[ok] >= lo[ok] - 1e-12) and np.all(p_true[ok] <= hi[ok] + 1e-12)


def test_duncan_davis_transfers_contain_truth(world):
    N, _, T23, T26, _ = _arrays(world)
    truth = (world["truth_tr"] / world["truth_tr"].sum(axis=1, keepdims=True))[ACTIVE_23]
    rlo, rhi = dd.rate_bounds(dd.aggregate_arrays(N, T23, T26))
    rlo, rhi = rlo[ACTIVE_23], rhi[ACTIVE_23]
    assert np.all(truth >= rlo - 1e-9) and np.all(truth <= rhi + 1e-9)


# ---------------------------------------------------------------------------- RxC
def test_rxc_exact_margins_and_recovers_age_matrix(world):
    N, X, T23, _, prov = _arrays(world)
    res = rx.estimate(N, X, T23, prov, n_boot=20)
    cells = res["cells"]
    assert np.allclose(cells.sum(axis=1), (N[:, None] * X).sum(axis=0), rtol=1e-6)
    assert np.allclose(cells.sum(axis=0), (N[:, None] * T23).sum(axis=0), rtol=1e-6)
    est = cells / cells.sum(axis=1, keepdims=True)
    truth = world["truth_age"] / world["truth_age"].sum(axis=1, keepdims=True)
    assert np.abs(est - truth).max() < 0.03
    assert np.all(est >= res["dd_lo"] - 1e-9) and np.all(est <= res["dd_hi"] + 1e-9)
    assert res["margin_error"] < 1e-6


def test_rxc_recovers_transfer_matrix_and_double_reading(world):
    N, _, T23, T26, prov = _arrays(world)
    res = rx.estimate(N, T23, T26, prov, n_boot=20)
    est = res["cells"] / res["cells"].sum(axis=1, keepdims=True)
    truth = world["truth_tr"] / world["truth_tr"].sum(axis=1, keepdims=True)
    big = world["truth_tr"].sum(axis=1) > 0.02 * world["truth_tr"].sum()
    assert np.abs(est[big] - truth[big]).max() < 0.05
    f = rx.result_frame(res, CATEGORIES, CATEGORIES, "origin", "destination", drop_rows=True, drop_cols=True)
    assert set(f["origin"]) == {CATEGORIES[i] for i in ACTIVE_23} and set(f["destination"]) == set(CATEGORIES)
    assert np.allclose(f.groupby("origin")["p_col_given_row"].sum(), 1)
    assert np.allclose(f.groupby("destination")["p_row_given_col"].sum(), 1)
    assert (f["p_col_given_row_ci_low"] <= f["p_col_given_row_ci_high"] + 1e-12).all()
    for col, ci in (("p_col_given_row", "p_col_given_row_ci"), ("p_row_given_col", "p_row_given_col_ci"),
                    ("votes_est", "votes_ci")):
        lo, hi, v = f[f"{ci}_low"], f[f"{ci}_high"], f[col]
        span = (hi - lo).abs().max()
        inside = (v >= lo - 0.5 * span) & (v <= hi + 0.5 * span)
        assert inside.mean() > 0.9, col


def test_rxc_handles_empty_group():
    rng = np.random.default_rng(0)
    X = np.column_stack([rng.uniform(0.2, 0.8, 300), np.zeros(300)])
    X[:, 1] = 1 - X[:, 0]
    X = np.column_stack([X, np.zeros(300)])
    T = np.column_stack([0.3 * X[:, 0] + 0.6 * X[:, 1], 0.7 * X[:, 0] + 0.4 * X[:, 1]])
    res = rx.estimate(np.full(300, 1000.0), X, T, np.arange(300) % 10, n_boot=5)
    assert np.isnan(res["beta"][2]).all() and res["cells"][2].sum() == 0
    assert res["beta"][0] == pytest.approx([0.3, 0.7], abs=1e-3)


# ---------------------------------------------------------------------------- pipeline completo
def _load(site_dir, name):
    return json.loads((site_dir / name).read_text(encoding="utf-8"))


def test_pipeline_writes_parquets(site):
    root, _ = site
    a = root / "analysis"
    for f in runner.PARQUETS.values():
        assert (a / f).exists(), f
    b = pd.read_parquet(a / "duncan_davis_bounds.parquet")
    assert set(b["epistemic_level"]) == {"bounds_exact"}
    assert {"profile", "transfer"} <= set(b["analysis"])
    assert (b["p_col_given_group_min"] <= b["p_col_given_group_max"] + 1e-12).all()
    p = pd.read_parquet(a / "ecological_profiles.parquet")
    assert {"ecological_inferred", "observed"} <= set(p["epistemic_level"])


def test_pipeline_granularity_cusec_and_manifest(site):
    _, site_dir = site
    man = _load(site_dir, "manifest.json")
    assert man["status"] == "ok" and not man["errors"]
    assert man["granularity"]["transfers"]["unit"] == "cusec"
    assert man["granularity"]["profiles"][E26]["unit"] == "cusec"
    assert man["total_bytes"] < 12 * 1024 * 1024
    for k in ("methodology", "limitations", "not_identifiable", "data_status", "outputs"):
        assert k in man
    assert man["data_status"][E26] == "provisional"


def test_overview_json(site, world):
    ov = _load(site[1], "overview.json")
    e = ov["elections"][E23]
    assert e["censo"] == sum(r["N"] for r in world["recs"])
    assert {"party", "votos", "pct_validos", "color"} <= set(e["parties"][0])
    assert ov["comparison"] and "delta_pp" in ov["comparison"][0]
    assert ov["granularity"]["transfers"]["unit"] == "cusec"


def test_profiles_json(site, world):
    pr = _load(site[1], "profiles.json")
    gs = pr["elections"][E23]["group_sets"]
    assert {"edad", "edad_80", "estudios", "renta_decil"} <= set(gs)
    rows = gs["edad"]["rows"]
    keys = {"group", "party", "votes", "p_party_given_group", "ci", "dd", "p_group_given_party", "ci_gp", "dd_gp"}
    assert keys <= set(rows[0])
    truth = world["truth_age"] / world["truth_age"].sum(axis=1, keepdims=True) * 100
    for r in rows:
        t = truth[AGES.index(r["group"]), CATEGORIES.index(r["party"])]
        assert r["dd"][0] - 1e-6 <= t <= r["dd"][1] + 1e-6
        assert abs(r["p_party_given_group"] - t) < 3
        for k, ci in (("p_party_given_group", "ci"), ("p_group_given_party", "ci_gp")):
            assert r[ci][0] - 2 <= r[k] <= r[ci][1] + 2, (r, k)
    assert gs["edad"]["ccaa_bounds"]
    assert gs["renta_decil"]["epistemic_level"] == "observed"


def test_transfers_json(site, world):
    tr = _load(site[1], "transfers.json")
    assert len(tr["nodes"]) == 2 * K - 2 and tr["links"]  # FA y SALF solo como destino
    keys = {"origin", "destination", "votes", "votes_ci", "pct_of_origin", "ci", "dd", "pct_of_destination"}
    assert keys <= set(tr["flows"][0])
    truth = world["truth_tr"] / world["truth_tr"].sum(axis=1, keepdims=True) * 100
    for f in tr["flows"]:
        t = truth[CATEGORIES.index(f["origin"]), CATEGORIES.index(f["destination"])]
        assert f["dd"][0] - 1e-6 <= t <= f["dd"][1] + 1e-6
    assert len(tr["loyalty"]) == K - 2
    assert tr["top_changes"]["provincias"] and tr["top_changes"]["municipios"]


def test_extremes_json(site):
    ex = _load(site[1], "extremes.json")
    keys = {v["key"] for v in ex["variables"]}
    assert {"renta_alta", "renta_baja", "envejecidas", "jovenes", "rurales", "urbanas", "paro"} <= keys
    v = ex["variables"][0]
    assert set(v["tops"]) == {"1", "5"}
    res = v["tops"]["5"]["results"]
    assert {"party", "pct_2023", "pct_2026", "delta_pp"} <= set(res[0])
    parts = {r["party"]: r for r in res}
    assert parts["PARTICIPACION"]["pct_2023"] is not None


def test_extremes_detect_age_gradient(site):
    ex = {v["key"]: v for v in _load(site[1], "extremes.json")["variables"]}
    pp_old = {r["party"]: r for r in ex["envejecidas"]["tops"]["5"]["results"]}["PP"]["pct_2023"]
    pp_young = {r["party"]: r for r in ex["jovenes"]["tops"]["5"]["results"]}["PP"]["pct_2023"]
    assert pp_old > pp_young


def test_shap_json(site):
    sh = _load(site[1], "shap.json")
    names = {t["target"] for t in sh["targets"]}
    assert {"PP_2023", "PP_2026", "VOX_2026", "SUMAR_PODEMOS_2026", "PARTICIPACION_2026", "delta_PP"} <= names
    t = next(t for t in sh["targets"] if t["target"] == "PP_2023")
    assert t["wls"]["r2"] is not None and {"feature", "coef_std", "p_value"} <= set(t["wls"]["coefs"][0])
    imp = t["hgb"]["importance"]
    assert {"feature", "mean_abs_shap", "direction"} <= set(imp[0])
    assert imp[0]["mean_abs_shap"] >= imp[-1]["mean_abs_shap"]
    assert sh["deciles"][E23]["renta_neta_media_persona"][0]["results"]["PP"] is not None


def test_maps_json(site):
    mp = _load(site[1], "map_provincias.json")
    mm = _load(site[1], "map_municipios.json")
    assert len(mp["features"]) == N_PROV and len(mm["features"]) == N_PROV * N_MUN
    f = mm["features"]["01001"]
    assert len(f["pct_2023"]) == len(mm["parties"]) and "delta_pp" in f
    assert {"winner_2023", "winner_2026", "participacion_2023", "renta_media", "edad_media", "paro_pct"} <= set(f)


def test_fallback_to_municipio_when_2026_lacks_sections(world, tmp_path):
    root, site_dir = tmp_path / "p", tmp_path / "s"
    write_world(world, root, sec_2026=False)
    ms.HGB_PARAMS["max_iter"] = 20
    ms.CV_FOLDS = 2
    assert runner.main(["--processed-dir", str(root), "--site-dir", str(site_dir), "--n-boot", "5", "--strict"]) == 0
    man = _load(site_dir, "manifest.json")
    assert man["granularity"]["transfers"]["unit"] == "cumun"
    assert man["granularity"]["profiles"][E23]["unit"] == "cusec"
    assert man["granularity"]["profiles"][E26]["unit"] == "cumun"
    assert any("cusec" in r for r in man["granularity"]["transfers"]["fallback_reasons"])
    tr = _load(site_dir, "transfers.json")
    assert tr["meta"]["unit"] == "cumun" and tr["meta"]["n_units"] == N_PROV * N_MUN


def test_missing_inputs_degrade_gracefully(tmp_path):
    site_dir = tmp_path / "s"
    assert runner.main(["--processed-dir", str(tmp_path / "vacio"), "--site-dir", str(site_dir), "--n-boot", "2"]) == 0
    man = _load(site_dir, "manifest.json")
    assert man["status"] == "blocked" and man["missing_inputs"]


# ---------------------------------------------------------------------------- ampliacion (saltos 2-4)
NEW_VARS = ["delta_renta_5y_pct", "delta_extranjeros_5y_pp", "pct_viviendas_alquiler", "pct_viviendas_propiedad",
            "tamano_medio_hogar", "pct_hogares_unipersonales", "pct_autonomos_reta", "pct_afiliados_agrario"]


def test_new_variables_reach_every_output(site):
    sh = _load(site[1], "shap.json")
    feats = {i["feature"] for t in sh["targets"] for i in t["hgb"]["importance"]}
    assert {"pct_viviendas_alquiler", "delta_renta_5y_pct", "pct_autonomos_reta", "pct_afiliados_agrario"} <= feats
    assert "pct_viviendas_propiedad" not in feats  # colineal con alquiler: solo deciles y extremos
    assert set(NEW_VARS) <= set(sh["deciles"][E23])
    ex = {v["variable"] for v in _load(site[1], "extremes.json")["variables"]}
    assert set(NEW_VARS) <= ex
    gs = _load(site[1], "profiles.json")["elections"][E23]["group_sets"]
    assert {"alquiler_decil", "delta_renta_decil", "autonomos_decil", "agrario_decil"} <= set(gs)
    f = _load(site[1], "map_municipios.json")["features"]["01001"]
    assert f["alquiler_pct"] is not None and f["delta_renta_5y_pct"] is not None


def test_profiles_stratified(site, world):
    st = _load(site[1], "profiles_stratified.json")
    strata = st["elections"][E23]["strata"]
    assert {"ccaa:01", "entorno:urbano", "entorno:rural", "ccaa_entorno:01:urbano"} <= set(strata)
    s = strata["ccaa:01"]
    assert s["kind"] == "ccaa" and s["n_units"] >= st["min_units"]
    assert s["block_type"] == "cumun"  # 3 provincias < 5 bloques -> municipios
    assert strata["entorno:urbano"]["block_type"] == "prov_code"
    rows = s["group_sets"]["edad"]["rows"]
    assert {"group", "party", "p_party_given_group", "ci", "dd", "p_group_given_party", "ci_gp", "dd_gp"} <= set(rows[0])
    truth = world["truth_age"] / world["truth_age"].sum(axis=1, keepdims=True) * 100
    errs = [abs(r["p_party_given_group"] - truth[AGES.index(r["group"]), CATEGORIES.index(r["party"])]) for r in rows]
    assert max(errs) < 8
    assert all(r["dd"][0] <= r["p_party_given_group"] + 0.1 and r["p_party_given_group"] <= r["dd"][1] + 0.1 for r in rows)
    assert "skipped" in st


def test_stratum_below_minimum_is_skipped(world, tmp_path, monkeypatch):
    from analysis import stratified
    from analysis.data import Context
    root = tmp_path / "p"
    write_world(world, root)
    monkeypatch.setattr(stratified, "MIN_UNITS", 150)
    ctx = Context(root, n_boot=2)
    df, skipped = stratified.run(ctx)
    assert any(s["stratum"].startswith("ccaa_entorno:") for s in skipped)
    assert not df.empty and (df.groupby(["election_id", "stratum"])["n_units"].first() >= 150).all()


def test_archetypes(site):
    ar = _load(site[1], "archetypes.json")
    assert ar["meta"]["k"] in (12, 14) and len(ar["archetypes"]) == ar["meta"]["k"]
    assert sum(a["n_units"] for a in ar["archetypes"]) == N_PROV * N_MUN * N_SEC
    labels = [a["label"] for a in ar["archetypes"]]
    assert len(set(labels)) == len(labels) and all(labels)
    a = ar["archetypes"][0]
    assert a["id"] == "A01"
    assert {"id", "label", "descriptors", "centroid_z", "n_units", "poblacion", "censo", "profile", "results",
            "participacion_2023", "participacion_2026"} <= set(a)
    assert {"party", "pct_2023", "pct_2026", "delta_pp"} <= set(a["results"][0])
    assert "pct_viviendas_alquiler" in a["profile"]
    rentas = [x["profile"]["renta_neta_media_persona"] for x in ar["archetypes"]]
    assert rentas[0] == max(rentas)  # A01 = centroide de mayor renta
    units = pd.read_parquet(site[0] / "analysis" / "micro_archetypes_units.parquet")
    assert len(units) == N_PROV * N_MUN * N_SEC


def test_archetype_labels_from_centroid():
    from analysis.archetypes import describe
    label, desc = describe(pd.Series({"log_renta": 1.4, "pct_65_plus": -0.7, "log_densidad": 0.1}))
    assert label == "Renta muy alta, joven" and len(desc) == 2
    assert describe(pd.Series({"log_renta": 0.1}))[0] == "Perfil medio"


def test_secciones_data(site):
    idx = _load(site[1], "secciones_data/index.json")
    assert len(idx["provincias"]) == N_PROV
    d = _load(site[1], "secciones_data/01.json")
    assert d["geojson"] == "geo/secciones/01.geojson" and len(d["features"]) == N_MUN * N_SEC
    f = d["features"]["0100101001"]
    assert len(f["pct_2023"]) == len(d["parties"])
    assert {"cumun", "winner_2023", "winner_2026", "delta_pp", "participacion_2023", "renta_media", "edad_media",
            "alquiler_pct", "tipo_entorno", "archetype", "split_index_2023"} <= set(f)


def test_mesas_and_anomaly_detection(site):
    d = _load(site[1], "mesas/01.json")
    cols = d["columns"]
    rows = {r[0]: dict(zip(cols, r)) for r in d["elections"][E23]["rows"]}
    assert rows[ANOMALY_MESA]["anomaly"] is True
    assert rows[ANOMALY_MESA]["z_global"] > 2.5 and rows[ANOMALY_MESA]["z_metric"] in ("PP", "VOX")
    allm = pd.read_parquet(site[0] / "analysis" / "mesa_anomalies.parquet")
    null = allm[allm["mesa_code"] != ANOMALY_MESA]
    sisters = allm["mesa_code"].str[:10] == ANOMALY_MESA[:10]
    assert null[~sisters[null.index]]["anomaly"].mean() < 0.04  # falsa alarma ~1,2 % esperada


def test_mesa_anomalies_unit():
    m = pd.DataFrame({"cusec": ["s"] * 3, "censo": [1000] * 3, "votantes": [700, 700, 700],
                      "validos": [690] * 3, "v_PP": [300, 305, 100], "v_VOX": [100, 98, 300],
                      "v_OTROS": [290, 287, 290]}, index=["a", "b", "c"])
    out = te.mesa_anomalies(m)
    assert out.loc["c", "anomaly"] and not out.loc[["a", "b"], "anomaly"].any()
    assert out.loc["c", "z_metric"] in ("PP", "VOX")


def test_split_ticket(site):
    sp = _load(site[1], "split_ticket.json")
    el = sp["elections"][E23]
    nat = el["national"]
    i_psoe, i_sumar = sp["parties"].index("PSOE"), sp["parties"].index("SUMAR")
    assert nat["diff_pp"][i_psoe] > 0 and nat["diff_pp"][i_sumar] < 0
    assert nat["split_index"] > 0
    assert len(el["provincias"]) == N_PROV and len(el["municipios"]) == N_PROV * N_MUN
    assert el["secciones_top"] and {"cusec", "split_index", "censo", "diff_pp"} <= set(el["secciones_top"][0])
    assert set(el["levels"]) == {"prov_code", "cumun", "cusec"}


def test_manifest_lazy_outputs(site):
    man = _load(site[1], "manifest.json")
    assert man["lazy_outputs"]["secciones_data/"]["files"] == N_PROV + 1
    assert man["lazy_outputs"]["mesas/"]["files"] == N_PROV + 1
    assert {"profiles_stratified.json", "archetypes.json", "split_ticket.json"} <= set(man["outputs"])
    assert man["territorial"]["mesas"]["available"] and man["territorial"]["split_ticket"]["available"]


def test_mesa_pair_is_ambiguous():
    m = pd.DataFrame({"cusec": ["s"] * 2, "censo": [1000] * 2, "votantes": [700, 700], "validos": [690] * 2,
                      "v_PP": [300, 100], "v_VOX": [100, 300], "v_OTROS": [290, 290]}, index=["a", "b"])
    out = te.mesa_anomalies(m)
    assert out["anomaly"].all() and out["anomaly_ambiguous"].all()


# ---------------------------------------------------------------------------- robustez ante huecos del INE
def _split_demo_years(root, nan_estudios: bool = False) -> None:
    """Imita el INE real: estudios y alquiler solo en la fila del censo 2021; edad en la del padron 2026."""
    path = root / "socioeconomic" / "ine_demografia_cusec.parquet"
    d = pd.read_parquet(path)
    censo_cols = ["pct_estudios_superiores", "pct_sin_estudios_primaria", "pct_viviendas_alquiler",
                  "pct_viviendas_propiedad", "tamano_medio_hogar", "pct_hogares_unipersonales"]
    old = d.assign(year=2021)
    old[[c for c in d.columns if c not in censo_cols + ["cusec", "cumun", "prov_code", "year"]]] = np.nan
    new = d.assign(year=2026)
    new[censo_cols] = np.nan
    if nan_estudios:
        old["pct_estudios_superiores"] = np.nan
    pd.concat([old, new], ignore_index=True).to_parquet(path)


def test_latest_coalesces_last_non_null_per_column():
    from analysis.data import _latest, column_years
    df = pd.DataFrame({"cusec": ["a", "a", "b"], "year": [2021, 2026, 2026],
                       "estudios": [30.0, np.nan, 40.0], "edad": [np.nan, 45.0, 50.0]})
    out = _latest(df, "cusec").set_index("cusec")
    assert out.loc["a", "estudios"] == 30.0 and out.loc["a", "edad"] == 45.0 and out.loc["a", "year"] == 2026
    assert column_years(df, "cusec") == {"estudios": 2026, "edad": 2026}
    assert column_years(df.iloc[:2], "cusec") == {"estudios": 2021, "edad": 2026}


def test_ine_columns_from_different_years_reach_rxc(world, tmp_path):
    from analysis.data import Context
    write_world(world, tmp_path)
    _split_demo_years(tmp_path)
    prof, tr, diag = rx.run(Context(tmp_path, n_boot=3, seed=0))
    sets = set(prof.loc[prof["election_id"] == E26, "group_set"])
    assert {"edad", "edad_80", "estudios", "alquiler_decil"} <= sets
    assert not tr.empty and "skipped" not in diag


def test_empty_group_set_does_not_break_others_or_transfers(world, tmp_path):
    from analysis.data import Context
    write_world(world, tmp_path)
    _split_demo_years(tmp_path, nan_estudios=True)  # 'estudios' existe pero con 0 filas validas
    ctx = Context(tmp_path, n_boot=3, seed=0)
    assert dd.profile_inputs(ctx, E26)["compositional"]["estudios"][0].empty
    prof, tr, diag = rx.run(ctx)
    sets = set(prof.loc[prof["group_type"] == "compositional", "group_set"])
    assert {"edad", "edad_80"} <= sets and "estudios" not in sets
    assert {s["key"] for s in diag["skipped"]} == {f"{E23}:estudios", f"{E26}:estudios"}
    assert not tr.empty and "transfers" in diag and "errors" not in diag


def test_estimate_and_fit_beta_reject_empty_inputs():
    with pytest.raises(ValueError):
        rx.estimate(np.zeros(0), np.zeros((0, 2)), np.zeros((0, 3)), np.zeros(0))
    with pytest.raises(ValueError):
        rx.estimate(np.ones(5), np.c_[np.ones(5), np.zeros(5)], np.full((5, 2), 0.5), np.arange(5))
    with pytest.raises(ValueError):
        rx.fit_beta(np.zeros((0, 0)), np.zeros((0, 3)), np.zeros((0, 3)), np.ones((0, 3)), np.zeros((0, 3)))


# ---------------------------------------------------------------------------- partidos nuevos en 2026
def test_transfers_new_party_2026(site, world):
    """FRENTE_AMPLIO y SALF: 0 votos en 2023. Solo aparecen como destino y su trasvase se recupera."""
    tr = _load(site[1], "transfers.json")
    ids = {n["id"] for n in tr["nodes"]}
    assert {"2026:FRENTE_AMPLIO", "2026:SALF"} <= ids and not {"2023:FRENTE_AMPLIO", "2023:SALF"} & ids
    assert "FRENTE_AMPLIO" not in tr["origins"] and "FRENTE_AMPLIO" in tr["destinations"]
    truth = world["truth_tr"] / world["truth_tr"].sum(axis=1, keepdims=True) * 100
    flows = {(f["origin"], f["destination"]): f for f in tr["flows"]}
    for o, d in (("SUMAR", "FRENTE_AMPLIO"), ("PSOE", "FRENTE_AMPLIO"), ("VOX", "SALF")):
        f, t = flows[(o, d)], truth[CATEGORIES.index(o), CATEGORIES.index(d)]
        assert f["dd"][0] - 1e-6 <= t <= f["dd"][1] + 1e-6
        assert abs(f["pct_of_origin"] - t) < 3, (o, d, f["pct_of_origin"], t)
    assert all(f["pct_of_origin"] is not None and f["pct_of_destination"] is not None for f in tr["flows"])
    pos = {n["id"]: i for i, n in enumerate(tr["nodes"])}
    assert any(lk["target"] == pos["2026:FRENTE_AMPLIO"] and lk["source"] == pos["2023:SUMAR"] for lk in tr["links"])


def test_new_parties_in_profiles_and_other_outputs(site):
    pr = _load(site[1], "profiles.json")
    for gs in ("edad", "renta_decil"):
        p23 = {r["party"] for r in pr["elections"][E23]["group_sets"][gs]["rows"]}
        p26 = {r["party"] for r in pr["elections"][E26]["group_sets"][gs]["rows"]}
        assert not set(NEW_2026) & p23 and set(NEW_2026) <= p26
        assert all(r["p_group_given_party"] is not None for r in pr["elections"][E26]["group_sets"][gs]["rows"])
    st = _load(site[1], "profiles_stratified.json")
    rows = st["elections"][E26]["strata"]["ccaa:01"]["group_sets"]["edad"]["rows"]
    assert set(NEW_2026) <= {r["party"] for r in rows}
    ex = _load(site[1], "extremes.json")
    res = {r["party"]: r for r in ex["variables"][0]["tops"]["5"]["results"]}
    assert set(NEW_2026) <= set(res) and res["FRENTE_AMPLIO"]["pct_2023"] == 0 and res["FRENTE_AMPLIO"]["pct_2026"] > 0
    arch = _load(site[1], "archetypes.json")
    assert set(NEW_2026) <= {r["party"] for r in arch["archetypes"][0]["results"]}
    targets = {t["target"] for t in _load(site[1], "shap.json")["targets"]}
    assert {"FRENTE_AMPLIO_2026", "SALF_2026"} <= targets
    assert not {"FRENTE_AMPLIO_2023", "delta_FRENTE_AMPLIO", "SALF_2023", "delta_SALF"} & targets


def test_canonical_party_names(site):
    info = _load(site[1], "overview.json")["party_info"]
    assert info["PSOE"]["name"] == "PSOE" and info["SUMAR"]["name"] == "Sumar"
    assert info["FRENTE_AMPLIO"] == {"name": "Frente Amplio", "color": "#B8D856"}  # color oficial del mapping
    assert info["SALF"]["name"] == "Se Acabó la Fiesta" and info["ABSTENCION"]["name"] == "Abstención"
    assert info["COMPROMIS"]["name"] == "Compromís" and info["ADELANTE_ANDALUCIA"]["name"] == "Adelante Andalucía"


# ---------------------------------------------------------------------------- colinealidad y participacion
def _collinear_age_world(n: int = 2000, seed: int = 0, gamma: float = 0.15):
    """Tramos de edad que varian 2-4 pp entre unidades y un efecto de barrio ligado a la edad que cambia
    por provincia: el escenario que en datos reales llevaba el RxC a los vertices (PP 0 % en 18-29)."""
    rng = np.random.default_rng(seed)
    X = rng.dirichlet(np.array([0.18, 0.25, 0.33, 0.24]) * 300, n)
    beta = np.array([  # PP PSOE VOX SUMAR POD SALF OTROS ABST
        [0.14, 0.15, 0.13, 0.10, 0.04, 0.04, 0.05, 0.35],
        [0.22, 0.19, 0.13, 0.09, 0.025, 0.02, 0.04, 0.265],
        [0.29, 0.25, 0.10, 0.07, 0.015, 0.01, 0.03, 0.235],
        [0.36, 0.31, 0.05, 0.04, 0.01, 0.005, 0.025, 0.20]])
    N = rng.integers(500, 2000, n).astype(float)
    blocks = rng.integers(0, 50, n)
    shift = rng.dirichlet(np.ones(8) * 5, 50)
    z = (X[:, 0] - X[:, 0].mean()) / X[:, 0].std() - (X[:, 3] - X[:, 3].mean()) / X[:, 3].std()
    gprov = rng.normal(1, 0.7, 50)
    eff = np.array([-1.0, -0.3, 0.2, 0.6, 1.0, 1.0, 0.3, 0.4])
    T, truth = np.zeros((n, 8)), np.zeros((4, 8))
    for i in range(n):
        mult = np.exp(gamma * gprov[blocks[i]] * z[i] * eff)
        bi = [(0.7 * b + 0.3 * shift[blocks[i]]) * mult for b in beta]
        bi = np.array([rng.dirichlet(40 * b / b.sum()) for b in bi])
        c = np.array([rng.multinomial(k, bi[g]) for g, k in enumerate(rng.multinomial(int(N[i]), X[i]))])
        truth += c
        T[i] = c.sum(axis=0) / N[i]
    return N, X, T, blocks, truth / truth.sum(axis=1, keepdims=True)


def test_rxc_no_vertex_collapse_under_collinear_age():
    N, X, T, blocks, truth = _collinear_age_world()
    old = rx.estimate(N, X, T, blocks, n_boot=0)  # sin suelo: reproduce el colapso visto con datos reales
    p_old = old["cells"] / old["cells"].sum(axis=1, keepdims=True)
    assert p_old[:, :2].min() < 0.005
    res = rx.estimate(N, X, T, blocks, n_boot=30, min_rate_ratio=rx.MIN_RATE_RATIO)
    cells = res["cells"]
    p = cells / cells.sum(axis=1, keepdims=True)
    p_gp = cells / cells.sum(axis=0, keepdims=True)
    assert p[:, :4].min() > 0.03  # PP, PSOE, VOX, SUMAR: ningun tramo cerca del 0 %
    assert p_gp.max() < 0.6  # ningun partido concentrado en un solo tramo
    assert np.abs(p - truth).max() < 0.08
    assert np.allclose(cells.sum(axis=1), (N[:, None] * X).sum(axis=0), rtol=1e-6)
    assert np.allclose(cells.sum(axis=0), (N[:, None] * T).sum(axis=0), rtol=1e-6)
    beta = res["beta"]
    assert np.all(beta >= res["dd_lo"] - 1e-9) and np.all(beta <= res["dd_hi"] + 1e-9)
    assert np.allclose(beta.sum(axis=1), 1)
    f = rx.result_frame(res, AGES, ["PP", "PSOE", "VOX", "SUMAR", "POD", "SALF", "OTROS", "ABST"], "group", "party")
    assert (f["p_col_given_row_ci_high"] - f["p_col_given_row_ci_low"]).max() < 0.15
    assert res["ridge"] > rx.RIDGE and res["ridge_cv"]["rule"].startswith("plausibility")


def test_rxc_transfers_keep_small_ridge(world):
    N, _, T23, T26, prov = _arrays(world)
    res = rx.estimate(N, T23, T26, prov, n_boot=0)
    assert res["ridge"] <= 1e-5 and res["ridge_cv"]["rule"] == "cv"


def test_overview_compares_resident_participation(world, tmp_path):
    from analysis import build_site_data as bs
    from analysis.data import Context
    write_world(world, tmp_path)
    path = tmp_path / "electoral" / "results_provincia.parquet"
    prov = pd.read_parquet(path)
    tot = prov[(prov["election_id"] == E23) & (prov["chamber"] == "congreso")].copy()
    cera = (tot["censo"] * 0.07).round()
    tot["censo"] += cera
    tot["votantes"] += (cera * 0.03).round()
    tot["validos"] += (cera * 0.03).round()
    tot["vote_scope"] = "total"
    pd.concat([prov, tot], ignore_index=True).to_parquet(path)
    ov = bs.build_overview(Context(tmp_path, n_boot=2, seed=0), {})
    e23, e26 = ov["elections"][E23], ov["elections"][E26]
    assert e23["vote_scope"] == "total" and e26["vote_scope"] == "resident"
    res = tot.drop_duplicates("prov_code")
    raw = prov[(prov["election_id"] == E23) & (prov["chamber"] == "congreso")].drop_duplicates("prov_code")
    resident = 100 * raw["votantes"].sum() / raw["censo"].sum()
    assert e23["participacion_pct"] == pytest.approx(100 * res["votantes"].sum() / res["censo"].sum(), abs=0.01)
    assert e23["participacion_resident_pct"] == pytest.approx(resident, abs=0.01)
    assert ov["participacion_compare_scope"] == "resident"
    assert ov["participacion_2023_comparable_pct"] == pytest.approx(resident, abs=0.01)
    assert ov["participacion_delta_pp"] == pytest.approx(e26["participacion_pct"] - resident, abs=0.02)
    naive = e26["participacion_pct"] - e23["participacion_pct"]
    assert abs(ov["participacion_delta_pp"] - naive) > 1  # el CERA inflaba el delta
