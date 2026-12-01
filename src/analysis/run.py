"""Orquestador del Agente 4: python -m analysis.run

Lee data/processed/{electoral,socioeconomic,geo}, escribe Parquet zstd en data/processed/analysis/ y
JSON compactos en web/site_data/. Si un modulo falla o faltan insumos, lo registra en manifest.json y
sigue con el resto (regla de oro del contrato); --strict devuelve codigo 1 en ese caso.
"""
from __future__ import annotations

import argparse
import logging
import time
import traceback
from pathlib import Path

import pandas as pd

from analysis import (archetypes, build_site_data, duncan_davis, ecological_rxc, extreme_sections,
                      multivariable_shap, stratified, territorial_export)
from analysis.data import E23, E26, REPO_ROOT, Context, public_info

log = logging.getLogger("analysis")

PARQUETS = {
    "bounds": "duncan_davis_bounds.parquet",
    "profiles": "ecological_profiles.parquet",
    "transfers": "vote_transfers_2023_2026.parquet",
    "extremes": "extreme_sections.parquet",
    "shap": "multivariable_shap.parquet",
    "deciles": "socioeconomic_deciles.parquet",
    "stratified": "ecological_profiles_stratified.parquet",
    "archetypes": "micro_archetypes.parquet",
    "archetype_units": "micro_archetypes_units.parquet",
    "split": "split_ticket.parquet",
    "mesas": "mesa_anomalies.parquet",
}


def _granularity(ctx: Context) -> dict:
    elections = ctx.available_elections()
    return {
        "profiles": {e: public_info(ctx.detect((e,), need_socio=True)) for e in elections},
        "transfers": public_info(ctx.detect((E23, E26), need_socio=False)) if {E23, E26} <= set(elections) else None,
        "common": public_info(ctx.detect(elections, need_socio=True)) if elections else None,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Analisis ecologico 100 % datos reales")
    ap.add_argument("--processed-dir", type=Path, default=REPO_ROOT / "data" / "processed")
    ap.add_argument("--site-dir", type=Path, default=REPO_ROOT / "web" / "site_data")
    ap.add_argument("--n-boot", type=int, default=100)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--strict", action="store_true")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    ctx = Context(args.processed_dir, n_boot=args.n_boot, seed=args.seed)
    if ctx.missing:
        log.warning("Insumos ausentes: %s", ", ".join(ctx.missing))
    results = {k: pd.DataFrame() for k in PARQUETS}
    errors, timings, diag = {}, {}, {}

    def step(name, fn):
        t0 = time.time()
        try:
            out = fn()
        except Exception:  # un modulo roto no debe tumbar el resto del pipeline
            errors[name] = traceback.format_exc(limit=5)
            log.error("Modulo %s fallo:\n%s", name, errors[name])
            out = None
        timings[name] = round(time.time() - t0, 2)
        log.info("%s: %.1fs", name, timings[name])
        return out

    out = step("duncan_davis", lambda: duncan_davis.run(ctx))
    if out is not None:
        results["bounds"] = out
    out = step("ecological_rxc", lambda: ecological_rxc.run(ctx))
    if out is not None:
        results["profiles"], results["transfers"], diag = out
        errors.update({f"ecological_rxc:{k}": v for k, v in diag.get("errors", {}).items()})
    out = step("extreme_sections", lambda: extreme_sections.run(ctx))
    if out is not None:
        results["extremes"] = out
    out = step("multivariable_shap", lambda: multivariable_shap.run(ctx))
    if out is not None:
        results["shap"], results["deciles"] = out
    out = step("stratified", lambda: stratified.run(ctx))
    if out is not None:
        results["stratified"], results["strata_skipped"] = out
    out = step("archetypes", lambda: archetypes.run(ctx))
    if out is not None:
        results["archetypes"], results["archetype_units"], results["archetype_meta"] = out

    extra_payloads, territorial = {}, {}
    out = step("split_ticket", lambda: territorial_export.split_ticket(ctx))
    split_cusec = {}
    if out is not None:
        payload, results["split"], territorial["split_ticket"], split_cusec = out
        extra_payloads["split_ticket.json"] = payload
    out = step("secciones_data", lambda: territorial_export.secciones_data(ctx, results["archetype_units"], split_cusec))
    if out is not None:
        extra_payloads.update(out[0])
        territorial["secciones_data"] = out[1]
    out = step("mesas", lambda: territorial_export.mesas(ctx))
    if out is not None:
        extra_payloads.update(out[0])
        results["mesas"], territorial["mesas"] = out[1], out[2]

    analysis_dir = args.processed_dir / "analysis"
    analysis_dir.mkdir(parents=True, exist_ok=True)
    written = {}
    for key, fname in PARQUETS.items():
        df = results[key]
        if not isinstance(df, pd.DataFrame) or df.empty:
            continue
        df.to_parquet(analysis_dir / fname, compression="zstd", compression_level=9, index=False)
        written[fname] = len(df)

    granularity = _granularity(ctx)
    extra = {"errors": errors, "timings_s": timings, "rxc_diagnostics": diag, "parquet_rows": written,
             "n_boot": args.n_boot, "seed": args.seed, "socio_years": ctx._cache.get("socio_years", {}),
             "territorial": territorial, "strata_skipped": results.get("strata_skipped", []),
             "status": "ok" if not errors and not ctx.missing else ("partial" if written else "blocked")}
    manifest = step("build_site_data", lambda: build_site_data.build_all(ctx, args.site_dir, results, granularity, extra,
                                                                           extra_payloads))
    if manifest is not None:
        build_site_data.write_json(analysis_dir / "manifest.json", manifest)
        log.info("site_data: %.2f MB, estado %s", manifest["total_bytes"] / 1e6, manifest["status"])
    failed = bool(errors) or manifest is None
    return 1 if (args.strict and failed) else 0


if __name__ == "__main__":
    raise SystemExit(main())
