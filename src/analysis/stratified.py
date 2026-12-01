"""Salto 2: RxC + cotas Duncan-Davis estratificados por CCAA, tipo de entorno y CCAA x entorno.

Mismo estimador que el nacional (ecological_rxc.estimate) aplicado dentro de cada estrato con al menos
MIN_UNITS unidades. Estimar por estrato relaja el supuesto de pautas comunes en toda Espana: cada CCAA
y cada tipo de entorno tiene su propia matriz. Bloques del bootstrap: provincias si el estrato tiene
>= MIN_BLOCKS; si no, municipios; si tampoco, las propias unidades (se documenta en block_type).
"""
from __future__ import annotations

import pandas as pd
from joblib import Parallel, delayed

from analysis import duncan_davis as dd
from analysis import ecological_rxc as rx
from analysis.data import CATEGORIES, Context

MIN_UNITS = 30
MIN_BLOCKS = 5
N_JOBS = -1  # todos los nucleos del runner (4 en GitHub Actions ubuntu-latest)
ENTORNOS = ("urbano", "intermedio", "rural")


def _strata(w: pd.DataFrame, socio: pd.DataFrame) -> list[dict]:
    ccaa = w["ccaa_code"].astype(str)
    ent = socio["tipo_entorno"].reindex(w.index) if "tipo_entorno" in socio.columns else None
    out = [{"id": f"ccaa:{c}", "kind": "ccaa", "ccaa": c, "entorno": None, "mask": ccaa == c}
           for c in sorted(ccaa.dropna().unique())]
    if ent is not None and ent.notna().any():
        out += [{"id": f"entorno:{e}", "kind": "entorno", "ccaa": None, "entorno": e, "mask": ent == e}
                for e in ENTORNOS if (ent == e).any()]
        out += [{"id": f"ccaa_entorno:{c}:{e}", "kind": "ccaa_entorno", "ccaa": c, "entorno": e,
                 "mask": (ccaa == c) & (ent == e)}
                for c in sorted(ccaa.dropna().unique()) for e in ENTORNOS if ((ccaa == c) & (ent == e)).any()]
    return out


def _blocks(w: pd.DataFrame, unit: str) -> tuple[pd.Series, str]:
    if w["prov_code"].nunique() >= MIN_BLOCKS:
        return w["prov_code"], "prov_code"
    if unit == "cusec" and "cumun" in w.columns and w["cumun"].nunique() >= MIN_BLOCKS:
        return w["cumun"], "cumun"
    return pd.Series(w.index, index=w.index), unit


def _estimate(task: dict, n_boot: int, seed: int) -> pd.DataFrame:
    res = rx.estimate(task["N"], task["X"], task["T"], task["blocks"], n_boot=n_boot, seed=seed,
                      min_rate_ratio=rx.MIN_RATE_RATIO)
    f = rx.result_frame(res, task["groups"], CATEGORIES, "group", "party",
                        drop_cols=True).rename(columns=rx.PROFILE_RENAME)
    return f.assign(**task["meta"], n_blocks=res["n_blocks"])


def run(ctx: Context) -> tuple[pd.DataFrame, list[dict]]:
    """Prepara una tarea por (eleccion, estrato, particion) y las reparte entre N_JOBS procesos."""
    tasks, skipped = [], []
    for eid in ctx.available_elections():
        pi = dd.profile_inputs(ctx, eid)
        if pi is None:
            continue
        for st in _strata(pi["wide"], pi["socio"]):
            n = int(st["mask"].sum())
            if n < MIN_UNITS:
                skipped.append({"election_id": eid, "stratum": st["id"], "n_units": n,
                                "reason": f"menos de {MIN_UNITS} unidades"})
                continue
            sub_idx = st["mask"][st["mask"]].index
            for name, (X, _src) in pi["compositional"].items():
                idx = rx._valid_units(pi["N"], X, pi["T"]).intersection(sub_idx)
                problem = rx.check_inputs(pi["N"][idx], X.loc[idx], pi["T"].loc[idx], MIN_UNITS)
                if problem:
                    skipped.append({"election_id": eid, "stratum": st["id"], "group_set": name,
                                    "n_units": len(idx), "reason": problem})
                    continue
                blocks, block_type = _blocks(pi["wide"].loc[idx], pi["unit"])
                tasks.append({
                    "N": pi["N"][idx].to_numpy(), "X": X.loc[idx].to_numpy(), "T": pi["T"].loc[idx].to_numpy(),
                    "blocks": blocks.to_numpy(), "groups": list(X.columns),
                    "meta": {"election_id": eid, "group_set": name, "stratum": st["id"], "stratum_kind": st["kind"],
                             "ccaa_code": st["ccaa"], "tipo_entorno": st["entorno"], "block_type": block_type,
                             "censo": float(pi["N"][idx].sum()), "unit": pi["unit"],
                             "data_status": pi["data_status"], "epistemic_level": "ecological_inferred"}})
    if not tasks:
        return pd.DataFrame(), skipped
    jobs = N_JOBS if len(tasks) > 4 else 1
    frames = Parallel(n_jobs=jobs)(delayed(_estimate)(t, ctx.n_boot, ctx.seed) for t in tasks)
    return pd.concat(frames, ignore_index=True), skipped
