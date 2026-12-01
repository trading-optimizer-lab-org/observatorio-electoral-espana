"""Inferencia ecologica RxC (epistemic_level="ecological_inferred").

Estimador en tres pasos, todo con NumPy/SciPy:
1. Matriz global beta (R x C) por minimos cuadrados ponderados por censo
       min sum_i N_i || T_i - X_i beta ||^2
   con filas en el simplex (sum_j beta_gj = 1, beta >= 0) y cada beta_gj dentro de las cotas
   agregadas de Duncan-Davis. Se resuelve por ADMM (paso cuadratico exacto + proyeccion exacta al
   simplex con cajas) sobre las matrices de Gram (R x R): el coste no depende del numero de unidades
   y es robusto al mal condicionamiento. Un termino ridge minimo (1e-6) empuja las filas no
   identificadas hacia el reparto nacional homogeneo en lugar de a un vertice arbitrario.
2. Raking/IPF exacto por unidad: la semilla N_i X_ig beta_gj se ajusta a los margenes reales de cada
   unidad (filas N_i X_ig, columnas N_i T_ij). Asi el agregado reproduce exactamente los totales
   observados y cada celda local respeta sus cotas de Duncan-Davis.
3. Bootstrap por bloques provinciales (remuestreo de provincias con reemplazo): re-estima beta y el
   raking en cada replica y da intervalos percentiles al 95 %.

Doble lectura: P(columna | grupo) y P(grupo | columna).
"""
from __future__ import annotations

import logging
import warnings

import numpy as np
import pandas as pd

from analysis import duncan_davis as dd
from analysis.data import CATEGORIES, E23, E26, Context

log = logging.getLogger(__name__)

NOT_IDENTIFIABLE = [
    {"variable": "religion", "motivo": "No existe registro censal por sección; solo encuestas (CIS), excluidas por diseño."},
    {"variable": "ideologia_declarada", "motivo": "Solo medible por encuesta; no hay dato administrativo."},
    {"variable": "sexo", "motivo": "Proporción ~50/50 casi constante entre secciones: sin varianza territorial "
                                    "las cotas son casi [0,1] y el RxC no identifica nada."},
    {"variable": "voto_individual_de_extranjeros", "motivo": "Los extranjeros no votan en generales; % extranjeros "
                                                            "solo se usa como contexto (deciles), no como grupo votante."},
    {"variable": "nuevos_votantes_y_fallecidos", "motivo": "La variación de censo 2023->2026 no se observa por "
                                                          "persona; las transferencias se estiman sobre proporciones de censo."},
]

RIDGE = 1e-6  # suelo numerico; la fuerza real se elige por validacion cruzada (choose_ridge)
# Rejilla de ridge relativa a la traza de la matriz de Gram (sus autovalores suman 1). Las direcciones con
# poca variacion entre unidades (autovalores << ridge) se encogen hacia el prior; las bien medidas no.
RIDGE_GRID = np.r_[RIDGE, np.logspace(-5, 0, 11)]
CV_FOLDS = 5
# Perfiles demograficos (edad, estudios): supuesto minimo de plausibilidad. Ningun grupo de millones de
# personas vota a un partido por debajo de MIN_RATE_RATIO veces su tasa media (salvo que las cotas
# Duncan-Davis lo obliguen). No se aplica a transferencias, donde los ceros son reales (PNV -> VOX).
MIN_RATE_RATIO = 0.2
MIN_RATE_SHARE = 0.005  # solo partidos con >= 0,5 % del censo; por debajo el ruido domina
BOOT_TOL = 1e-6  # replicas: mueve los IC < 0,02 pp (medido), muy por debajo del ruido Monte Carlo del bootstrap
EPS = 1e-6


def _box(x: np.ndarray, lb: np.ndarray, ub: np.ndarray) -> np.ndarray:
    return np.minimum(np.maximum(x, lb), ub)  # mas rapido que np.clip en matrices pequenas


def _project(v: np.ndarray, lb: np.ndarray, ub: np.ndarray) -> np.ndarray:
    """Proyeccion euclidea exacta de cada fila sobre {lb <= b <= ub, sum(b) = 1}.

    La solucion es b = clip(v - tau, lb, ub); f(tau) = sum clip(...) es lineal a trozos y decreciente,
    asi que se evalua en todos los puntos de quiebre (v - ub, v - lb) y se interpola el cruce con 1.
    """
    bp = np.sort(np.concatenate([v - ub, v - lb], axis=1), axis=1)  # (R, 2C)
    f = _box(v[:, None, :] - bp[:, :, None], lb[:, None, :], ub[:, None, :]).sum(axis=2)  # decreciente
    k = np.minimum(np.maximum((f >= 1).sum(axis=1) - 1, 0), bp.shape[1] - 2)
    rows = np.arange(len(v))
    t0, t1, f0, f1 = bp[rows, k], bp[rows, k + 1], f[rows, k], f[rows, k + 1]
    with np.errstate(divide="ignore", invalid="ignore"):
        tau = np.where(f0 != f1, t0 + (f0 - 1) * (t1 - t0) / (f0 - f1), t0)
    return _box(v - tau[:, None], lb, ub)


def fit_beta(Q: np.ndarray, B: np.ndarray, lb: np.ndarray, ub: np.ndarray, prior: np.ndarray,
             max_iter: int = 20000, tol: float = 1e-8, x0: np.ndarray | None = None,
             ridge: float = RIDGE) -> np.ndarray:
    """min tr(b'Qb) - 2 tr(B'b) + ridge ||b - prior||^2 con filas en simplex y caja Duncan-Davis.

    ridge va en la escala de Q / traza(Q): en la base de autovectores, cada componente se encoge por
    ev / (ev + ridge), asi que solo actuan sobre las combinaciones de grupos casi colineales.

    Problema convexo resuelto por ADMM: el paso cuadratico es exacto (autodescomposicion R x R
    precalculada), asi que converge aunque Q este mal condicionado; el paso de restricciones es la
    proyeccion exacta _project; rho se reequilibra con los residuos primal/dual. Devuelve un punto factible.
    """
    if Q.size == 0 or B.size == 0 or Q.shape[0] != B.shape[0]:
        raise ValueError(f"fit_beta sin datos: Q{Q.shape}, B{B.shape}")
    scale = max(np.trace(Q), 1e-12)
    Qs, Bs = Q / scale, B / scale
    ev, V = np.linalg.eigh(Qs)
    rho = 2 * np.sqrt(max(ev.min() + ridge, 1e-8) * (ev.max() + ridge))

    def inverse(r):
        return (V / (2 * ev + 2 * ridge + r)) @ V.T

    inv = inverse(rho)
    lin = 2 * Bs + 2 * ridge * prior
    z = _project(prior if x0 is None else x0, lb, ub)
    u = np.zeros_like(z)
    for it in range(max_iter):
        b = inv @ (lin + rho * (z - u))
        z_old = z
        z = _project(b + u, lb, ub)
        u += b - z
        r_pri, r_dual = np.abs(b - z).max(), rho * np.abs(z - z_old).max()
        if r_pri < tol and r_dual < tol * rho:
            break
        if it % 20 == 19 and (r_pri > 10 * r_dual or r_dual > 10 * r_pri):
            factor = 2.0 if r_pri > r_dual else 0.5
            rho *= factor
            u /= factor
            inv = inverse(rho)
    return z


def rake(seed: np.ndarray, r: np.ndarray, c: np.ndarray, max_iter: int = 300, tol: float = 1e-9) -> np.ndarray:
    """IPF vectorizado: seed (n,R,C) ajustado a margenes de fila r (n,R) y columna c (n,C)."""
    M = seed.copy()
    total = max(r.sum(), 1e-12)
    for _ in range(max_iter):
        rs = M.sum(axis=2)
        M *= np.divide(r, rs, out=np.zeros_like(r), where=rs > 0)[:, :, None]
        cs = M.sum(axis=1)
        M *= np.divide(c, cs, out=np.zeros_like(c), where=cs > 0)[:, None, :]
        if np.abs(M.sum(axis=2) - r).sum() / total < tol:
            break
    return M


def _seed(beta: np.ndarray, r: np.ndarray, c: np.ndarray) -> np.ndarray:
    mask = (r[:, :, None] > 0) & (c[:, None, :] > 0)
    return r[:, :, None] * (beta[None] + EPS) * mask


def _derived(cells: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(..., R, C) -> P(col | row), P(row | col). Vale para la matriz puntual y para las replicas."""
    with np.errstate(divide="ignore", invalid="ignore"):
        return cells / cells.sum(axis=-1, keepdims=True), cells / cells.sum(axis=-2, keepdims=True)


MIN_UNITS = 20  # por debajo, la regresion ecologica no tiene variacion suficiente entre unidades


def check_inputs(N, X, T, min_units: int = 1) -> str | None:
    """Motivo por el que no se puede estimar, o None si los datos valen."""
    N, X, T = (np.asarray(a, float) for a in (N, X, T))
    if X.ndim != 2 or T.ndim != 2 or len(N) == 0 or len(X) != len(N) or len(T) != len(N):
        return f"sin unidades o formas incoherentes: N{N.shape}, X{X.shape}, T{T.shape}"
    if len(N) < min_units:
        return f"{len(N)} unidades válidas (< {min_units})"
    if not (np.isfinite(N).all() and np.isfinite(X).all() and np.isfinite(T).all()):
        return "valores no finitos en N, X o T"
    if (N <= 0).any() or (X.sum(axis=1) <= 0).any() or (T.sum(axis=1) <= 0).any():
        return "unidades con censo nulo o filas de X/T que no suman > 0"
    if ((N[:, None] * X).sum(axis=0) > 0).sum() < 2:
        return "menos de 2 grupos con electorado > 0"
    return None


def _valid_units(N: pd.Series, X: pd.DataFrame, T: pd.DataFrame) -> pd.Index:
    """Unidades con censo > 0 y filas de X y T completas y con suma > 0."""
    idx = X.index.intersection(T.index).intersection(N.index)
    n, x, t = N.reindex(idx), X.reindex(idx), T.reindex(idx)
    ok = (n > 0) & x.notna().all(axis=1) & (x.sum(axis=1) > 0) & t.notna().all(axis=1) & (t.sum(axis=1) > 0)
    return idx[ok.to_numpy()]


def choose_ridge(solve, nb: int, Qb: np.ndarray, Bb: np.ndarray, wb: np.ndarray, seed: int) -> tuple[float, dict]:
    """Ridge por validacion cruzada dejando fuera bloques enteros (provincias).

    Con grupos casi colineales (tramos de edad que varian 2-4 pp entre secciones) cualquier efecto de
    contexto ligado a la composicion se atribuye a los individuos y la solucion salta a los vertices
    (0 % / 100 %). Esa extrapolacion no se sostiene fuera de las provincias donde se ajusto, y la
    validacion por bloques la penaliza. Regla de una desviacion tipica (emparejada por pliegue): el
    ridge mas fuerte cuyo error fuera de muestra no es significativamente peor que el minimo. Con datos
    bien condicionados (transferencias) el error sube enseguida con el ridge y se queda pequeno.
    """
    if nb < 3:
        return RIDGE, {"method": "fixed", "reason": f"{nb} bloques (< 3)"}
    k = min(CV_FOLDS, nb)
    fold = np.random.default_rng(seed + 7919).permutation(nb) % k
    err = np.zeros((len(RIDGE_GRID), k))
    for f in range(k):
        val = (fold == f).astype(float)
        Qv, Bv = np.einsum("b,brs->rs", val, Qb), np.einsum("b,brc->rc", val, Bb)
        x0 = None
        for j, lam in enumerate(RIDGE_GRID):
            b, _, _ = solve(1.0 - val, x0=x0, tol=BOOT_TOL, ridge=lam)
            x0 = b
            err[j, f] = (np.sum(b * (Qv @ b)) - 2 * np.sum(Bv * b)) / max(val @ wb, 1e-12)
    j0 = int(np.argmin(err.mean(axis=1)))
    pick = j0
    for j in range(j0 + 1, len(RIDGE_GRID)):
        d = err[j] - err[j0]
        if d.mean() > d.std(ddof=1) / np.sqrt(k):
            break
        pick = j
    excess = (err.mean(axis=1) - err[j0].mean()).tolist()
    return float(RIDGE_GRID[pick]), {"method": "block_cv_1se", "folds": k, "grid": RIDGE_GRID.tolist(),
                                      "cv_excess": excess, "argmin": float(RIDGE_GRID[j0])}


def _implausible(beta: np.ndarray, prior: np.ndarray, ub: np.ndarray, ratio: float) -> float:
    """Peor deficit de beta frente al suelo min(ratio * tasa media, cota DD superior); <= 0 si lo cumple."""
    floor = np.minimum(ratio * prior, ub)
    mask = prior >= MIN_RATE_SHARE
    return float((floor - beta)[mask].max()) if mask.any() else 0.0


def estimate(N, X, T, blocks, n_boot: int = 100, seed: int = 0, min_rate_ratio: float | None = None) -> dict:
    """RxC completo. N (n,), X (n,R), T (n,C) con filas que suman 1; blocks (n,) etiqueta de bloque.

    Devuelve cells (R,C) votos estimados con margenes exactos, beta homogenea, cotas DD agregadas,
    replicas bootstrap y diagnosticos.
    """
    N = np.asarray(N, float)
    X = np.asarray(X, float)
    T = np.asarray(T, float)
    problem = check_inputs(N, X, T)
    if problem:
        raise ValueError(f"estimate: {problem}")
    X = X / X.sum(axis=1, keepdims=True)
    T = T / T.sum(axis=1, keepdims=True)
    R_full, C_full = X.shape[1], T.shape[1]
    ar = (N[:, None] * X).sum(axis=0) > 0
    ac = (N[:, None] * T).sum(axis=0) > 0
    Xa, Ta = X[:, ar], T[:, ac]
    R, C = Xa.shape[1], Ta.shape[1]
    w = N / N.sum()

    codes, bidx = np.unique(np.asarray(blocks).astype(str), return_inverse=True)
    nb = len(codes)
    Qb = np.zeros((nb, R, R))
    Bb = np.zeros((nb, R, C))
    lo_b = np.zeros((nb, R, C))
    hi_b = np.zeros((nb, R, C))
    size_b = np.zeros((nb, R))
    wb = np.zeros(nb)
    for b in range(nb):
        m = bidx == b
        xw = Xa[m] * w[m, None]
        Qb[b] = xw.T @ Xa[m]
        wb[b] = w[m].sum()
        Bb[b] = xw.T @ Ta[m]
        agg = dd.aggregate_arrays(N[m], Xa[m], Ta[m])
        lo_b[b], hi_b[b], size_b[b] = agg["votes_lo"], agg["votes_hi"], agg["group_size"]

    def solve(counts, x0=None, tol=1e-8, ridge=RIDGE):
        size = np.einsum("b,br->r", counts, size_b)[:, None]
        with np.errstate(divide="ignore", invalid="ignore"):
            lb = np.nan_to_num(np.einsum("b,brc->rc", counts, lo_b) / size, nan=0.0)
            ub = np.nan_to_num(np.einsum("b,brc->rc", counts, hi_b) / size, nan=1.0)
        lb, ub = np.clip(lb, 0, 1), np.clip(np.maximum(ub, lb), 0, 1)
        Bc = np.einsum("b,brc->rc", counts, Bb)
        col = Bc.sum(axis=0) / max(Bc.sum(), 1e-12)
        prior = np.repeat(col[None], R, axis=0)
        return fit_beta(np.einsum("b,brs->rs", counts, Qb), Bc, lb, ub, prior, x0=x0, tol=tol, ridge=ridge), lb, ub

    ones = np.ones(nb)
    ridge, ridge_cv = choose_ridge(solve, nb, Qb, Bb, wb, seed)
    beta, lb, ub = solve(ones, ridge=ridge)
    ridge_cv["rule"] = "cv"
    if min_rate_ratio:
        # Colinealidad + efectos de contexto ligados a la composicion: la solucion salta a los vertices
        # (0 % / 100 %) y la validacion cruzada no lo detecta (el patron ecologico si predice). Se sube
        # el ridge por la rejilla hasta que ningun grupo cae bajo el suelo de plausibilidad.
        prior = np.repeat((Bb.sum(axis=0).sum(axis=0) / max(Bb.sum(), 1e-12))[None], R, axis=0)
        for lam in RIDGE_GRID[RIDGE_GRID > ridge]:
            if _implausible(beta, prior, ub, min_rate_ratio) <= 1e-6:
                break
            ridge = float(lam)
            beta, lb, ub = solve(ones, x0=beta, ridge=ridge)
            ridge_cv["rule"] = f"plausibility_floor_{min_rate_ratio:g}"
    r = N[:, None] * Xa
    c = N[:, None] * Ta
    M = rake(_seed(beta, r, c), r, c)
    cells = M.sum(axis=0)

    # Replicas: arranque en caliente desde el raking puntual; 3 iteraciones dejan un error relativo
    # en el agregado < 1e-5 (medido), muy por debajo de la anchura de los IC.
    rng = np.random.default_rng(seed)
    boot = np.full((n_boot, R, C), np.nan)
    M32, r32, c32 = M.astype(np.float32), r.astype(np.float32), c.astype(np.float32)
    for k in range(n_boot):
        counts = rng.multinomial(nb, ones / nb).astype(float)
        beta_k, _, _ = solve(counts, x0=beta, tol=BOOT_TOL, ridge=ridge)
        ratio = ((beta_k + EPS) / (beta + EPS)).astype(np.float32)
        Mk = rake(M32 * ratio[None], r32, c32, max_iter=3, tol=0.0)
        boot[k] = np.einsum("i,irc->rc", counts[bidx].astype(np.float32), Mk, dtype=np.float64)

    That = Xa @ beta
    resid = ((Ta - That) ** 2 * w[:, None]).sum()
    tot = ((Ta - (w[:, None] * Ta).sum(axis=0)) ** 2 * w[:, None]).sum()

    def embed(a, fill, absent_col=None):
        """Columnas sin votos: tasa exacta 0 (absent_col); filas sin electorado: indefinidas (fill)."""
        shape = a.shape[:-2] + (R_full, C_full)
        out = np.full(shape, fill, dtype=float)
        if absent_col is not None:
            out[(..., *np.ix_(ar, ~ac))] = absent_col
        out[(..., *np.ix_(ar, ac))] = a
        return out

    return {
        "cells": embed(cells, 0.0),
        "beta": embed(beta, np.nan, 0.0),
        "dd_lo": embed(lb, np.nan, 0.0),
        "dd_hi": embed(ub, np.nan, 0.0),
        "boot": embed(boot, 0.0),
        "fit_r2": float(1 - resid / tot) if tot > 0 else float("nan"),
        "margin_error": float(np.abs(M.sum(axis=2) - r).sum() / max(r.sum(), 1e-12)),
        "n_units": int(len(N)),
        "n_blocks": int(nb),
        "n_boot": int(n_boot),
        "ridge": ridge,
        "ridge_cv": ridge_cv,
        "active_rows": ar,
        "active_cols": ac,
    }


def result_frame(res: dict, rows: list[str], cols: list[str], row_name: str, col_name: str,
                 drop_rows: bool = False, drop_cols: bool = False) -> pd.DataFrame:
    """Tabla larga con votos, doble lectura, IC 95 % bootstrap y cotas Duncan-Davis.

    drop_rows / drop_cols quitan las filas (grupos u origenes) y columnas (partidos) sin ningun voto, p. ej.
    FRENTE_AMPLIO y SALF en 2023: no tienen tasas definidas y dejarian nodos vacios en el Sankey.
    """
    keep = np.ones(res["cells"].shape, bool)
    if drop_rows:
        keep &= res["active_rows"][:, None]
    if drop_cols:
        keep &= res["active_cols"][None, :]
    return _result_frame(res, rows, cols, row_name, col_name)[keep.ravel()].reset_index(drop=True)


def _result_frame(res: dict, rows: list[str], cols: list[str], row_name: str, col_name: str) -> pd.DataFrame:
    cells = res["cells"]
    p_cg, p_gc = _derived(cells)
    b_cg, b_gc = _derived(res["boot"])

    def q(a, p):
        if not res["n_boot"]:
            return np.full(cells.shape, np.nan)
        with warnings.catch_warnings():  # filas/columnas sin votos: todo NaN, se descartan con drop_rows/cols
            warnings.filterwarnings("ignore", "All-NaN slice", RuntimeWarning)
            return np.nanpercentile(a, p, axis=0)

    size = cells.sum(axis=1, keepdims=True)
    col_total = cells.sum(axis=0, keepdims=True)
    with np.errstate(divide="ignore", invalid="ignore"):
        dd_gc_lo = res["dd_lo"] * size / col_total
        dd_gc_hi = res["dd_hi"] * size / col_total
    R, C = cells.shape
    return pd.DataFrame({
        row_name: np.repeat(rows, C),
        col_name: np.tile(cols, R),
        "votes_est": cells.ravel(),
        "votes_ci_low": q(res["boot"], 2.5).ravel(),
        "votes_ci_high": q(res["boot"], 97.5).ravel(),
        "p_col_given_row": p_cg.ravel(),
        "p_col_given_row_ci_low": q(b_cg, 2.5).ravel(),
        "p_col_given_row_ci_high": q(b_cg, 97.5).ravel(),
        "p_row_given_col": p_gc.ravel(),
        "p_row_given_col_ci_low": q(b_gc, 2.5).ravel(),
        "p_row_given_col_ci_high": q(b_gc, 97.5).ravel(),
        "dd_min": res["dd_lo"].ravel(),
        "dd_max": res["dd_hi"].ravel(),
        "dd_row_given_col_min": np.clip(dd_gc_lo, 0, 1).ravel(),
        "dd_row_given_col_max": np.clip(dd_gc_hi, 0, 1).ravel(),
        "beta_homogeneous": res["beta"].ravel(),
        "fit_r2": res["fit_r2"],
        "margin_error": res["margin_error"],
        "n_units": res["n_units"],
        "n_boot": res["n_boot"],
    })


PROFILE_RENAME = {
    "p_col_given_row": "p_party_given_group", "p_col_given_row_ci_low": "p_party_given_group_ci_low",
    "p_col_given_row_ci_high": "p_party_given_group_ci_high", "p_row_given_col": "p_group_given_party",
    "p_row_given_col_ci_low": "p_group_given_party_ci_low", "p_row_given_col_ci_high": "p_group_given_party_ci_high",
    "dd_min": "dd_party_given_group_min", "dd_max": "dd_party_given_group_max",
    "dd_row_given_col_min": "dd_group_given_party_min", "dd_row_given_col_max": "dd_group_given_party_max",
}
TRANSFER_RENAME = {
    "p_col_given_row": "pct_of_origin", "p_col_given_row_ci_low": "pct_of_origin_ci_low",
    "p_col_given_row_ci_high": "pct_of_origin_ci_high", "p_row_given_col": "pct_of_destination",
    "p_row_given_col_ci_low": "pct_of_destination_ci_low", "p_row_given_col_ci_high": "pct_of_destination_ci_high",
    "dd_min": "dd_pct_of_origin_min", "dd_max": "dd_pct_of_origin_max",
    "dd_row_given_col_min": "dd_pct_of_destination_min", "dd_row_given_col_max": "dd_pct_of_destination_max",
}


def _observed_profile(N, X: pd.DataFrame, T: pd.DataFrame) -> pd.DataFrame:
    """Grupos contextuales (deciles): la celda es observada, P(col|decil) exacta."""
    cells = X.to_numpy().T @ (N.to_numpy()[:, None] * T.to_numpy())
    p_cg, p_gc = _derived(cells)
    R, C = cells.shape
    rows, cols = list(X.columns), list(T.columns)
    return pd.DataFrame({
        "group": np.repeat(rows, C), "party": np.tile(cols, R), "votes_est": cells.ravel(),
        "p_party_given_group": p_cg.ravel(), "dd_party_given_group_min": p_cg.ravel(),
        "dd_party_given_group_max": p_cg.ravel(), "p_group_given_party": p_gc.ravel(),
        "dd_group_given_party_min": p_gc.ravel(), "dd_group_given_party_max": p_gc.ravel(),
        "n_units": len(N),
    })


def _profiles(ctx: Context, eid: str, diag: dict) -> list[pd.DataFrame]:
    profiles = []
    pi = dd.profile_inputs(ctx, eid)
    if pi is None:
        return profiles
    for name, (X, _src) in pi["compositional"].items():
        key = f"{eid}:{name}"
        try:
            idx = _valid_units(pi["N"], X, pi["T"])
            problem = check_inputs(pi["N"][idx], X.loc[idx], pi["T"].loc[idx], MIN_UNITS)
            if problem:
                diag.setdefault("skipped", []).append({"key": key, "reason": problem, "n_units": len(idx)})
                log.warning("RxC %s omitido: %s", key, problem)
                continue
            res = estimate(pi["N"][idx], X.loc[idx], pi["T"].loc[idx], pi["wide"].loc[idx, "prov_code"],
                           n_boot=ctx.n_boot, seed=ctx.seed, min_rate_ratio=MIN_RATE_RATIO)
        except Exception as exc:  # un group_set roto no debe tumbar los demas ni las transferencias
            diag.setdefault("skipped", []).append({"key": key, "reason": f"error: {exc!r}"})
            log.exception("RxC %s fallo", key)
            continue
        f = result_frame(res, list(X.columns), CATEGORIES, "group", "party",
                         drop_cols=True).rename(columns=PROFILE_RENAME)
        profiles.append(f.assign(election_id=eid, group_set=name, group_type="compositional",
                                 unit=pi["unit"], data_status=pi["data_status"],
                                 epistemic_level="ecological_inferred"))
        diag[key] = {"fit_r2": res["fit_r2"], "margin_error": res["margin_error"],
                     "n_units": res["n_units"], "n_blocks": res["n_blocks"], "ridge": res["ridge"],
                     "ridge_rule": res["ridge_cv"]["rule"]}
    for name, (X, _src, thr) in pi["contextual"].items():
        key = f"{eid}:{name}"
        try:
            idx = X.index.intersection(_valid_units(pi["N"], X, pi["T"]))
            if len(idx) == 0:
                diag.setdefault("skipped", []).append({"key": key, "reason": "sin unidades válidas"})
                continue
            f = _observed_profile(pi["N"][idx], X.loc[idx], pi["T"].loc[idx])
            f = f[f["party"].isin(dd.active_categories(pi["N"][idx], pi["T"].loc[idx]))]
        except Exception as exc:
            diag.setdefault("skipped", []).append({"key": key, "reason": f"error: {exc!r}"})
            log.exception("Perfil %s fallo", key)
            continue
        f["threshold_max"] = f["group"].map(dict(zip(X.columns, thr)))
        profiles.append(f.assign(election_id=eid, group_set=name, group_type="contextual_decile",
                                 unit=pi["unit"], data_status=pi["data_status"], epistemic_level="observed"))
    return profiles


def _transfers(ctx: Context, diag: dict) -> pd.DataFrame:
    ti = dd.transfer_inputs(ctx)
    if ti is None:
        return pd.DataFrame()
    problem = check_inputs(ti["N"], ti["X"], ti["T"], MIN_UNITS)
    if problem:
        diag.setdefault("skipped", []).append({"key": "transfers", "reason": problem})
        log.warning("Transferencias omitidas: %s", problem)
        return pd.DataFrame()
    res = estimate(ti["N"], ti["X"], ti["T"], ti["prov_code"], n_boot=ctx.n_boot, seed=ctx.seed)
    transfers = result_frame(res, CATEGORIES, CATEGORIES, "origin", "destination",
                             drop_rows=True, drop_cols=True).rename(columns=TRANSFER_RENAME)
    transfers["is_loyalty"] = transfers["origin"] == transfers["destination"]
    transfers = transfers.assign(
        origin_election=E23, destination_election=E26, unit=ti["unit"],
        censo_2023=ti["censo_2023"], censo_2026=ti["censo_2026"], data_status=ti["data_status"],
        epistemic_level="ecological_inferred")
    diag["transfers"] = {"fit_r2": res["fit_r2"], "margin_error": res["margin_error"],
                         "n_units": res["n_units"], "n_blocks": res["n_blocks"], "ridge": res["ridge"],
                         "ridge_rule": res["ridge_cv"]["rule"]}
    return transfers


def run(ctx: Context) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """Perfiles por eleccion y transferencias en bloques protegidos por separado: un fallo en uno queda
    registrado en diag["skipped"] o diag["errors"] y no impide calcular el resto."""
    profiles, diag = [], {}
    for eid in ctx.available_elections():
        try:
            profiles += _profiles(ctx, eid, diag)
        except Exception as exc:
            diag.setdefault("errors", {})[f"profiles:{eid}"] = repr(exc)
            log.exception("Perfiles %s fallaron", eid)
    try:
        transfers = _transfers(ctx, diag)
    except Exception as exc:
        diag.setdefault("errors", {})["transfers"] = repr(exc)
        log.exception("Transferencias fallaron")
        transfers = pd.DataFrame()
    prof = pd.concat(profiles, ignore_index=True) if profiles else pd.DataFrame()
    return prof, transfers, diag
