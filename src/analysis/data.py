"""Carga de insumos procesados, deteccion de granularidad comun y tablas por unidad territorial.

Unidades posibles: "cusec" (seccion censal) o "cumun" (municipio). Para cada analisis se elige la
maxima granularidad comun entre las elecciones implicadas y el INE, exigiendo una cobertura minima
del censo; si no se alcanza se degrada a municipio y se documenta el motivo.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[2]
E23 = "2023_07_23_GEN"
E26 = "2026_11_29_GEN"
ELECTIONS = (E23, E26)
ELECTION_LABELS = {E23: "23J 2023", E26: "29N 2026"}
ELECTION_DATES = {E23: "2023-07-23", E26: "2026-11-29"}
# FRENTE_AMPLIO y SALF solo concurren en 2026 (0 votos en 2023): los modulos quitan las categorias sin votos
# de cada eleccion en vez de publicarlas vacias.
PARTIES = ["PP", "PSOE", "VOX", "SUMAR", "FRENTE_AMPLIO", "PODEMOS", "SALF", "ERC", "JUNTS", "EH_BILDU", "PNV"]
CATEGORIES = PARTIES + ["OTROS", "ABSTENCION"]
MIN_COVERAGE = 0.85

FILES = {
    "res_sec": "electoral/results_seccion.parquet",
    "res_mun": "electoral/results_municipio.parquet",
    "res_prov": "electoral/results_provincia.parquet",
    "party_map": "electoral/party_mapping.parquet",
    "renta": "socioeconomic/ine_renta_cusec.parquet",
    "demo": "socioeconomic/ine_demografia_cusec.parquet",
    "empleo": "socioeconomic/empleo_vivienda_mun.parquet",
    "geo": "geo/geo_features_cusec.parquet",
}
CODE_WIDTHS = {"ccaa_code": 2, "prov_code": 2, "cumun": 5, "dist_code": 7, "cusec": 10}
FINE_KEY = {"res_sec": "cusec", "res_mun": "cumun", "res_prov": "prov_code"}
SOURCES_BY_LEVEL = {
    "cusec": ["res_sec"],
    "cumun": ["res_mun", "res_sec"],
    "prov_code": ["res_prov", "res_mun", "res_sec"],
}
TOTAL_COLS = ["censo", "votantes", "validos", "blancos", "nulos"]
SOCIO_NUMERIC = [
    "renta_neta_media_persona", "renta_neta_media_hogar", "renta_mediana_uc", "gini", "p80_p20",
    "pct_ingresos_pensiones", "pct_ingresos_salarios", "pct_ingresos_desempleo", "tasa_pobreza_60",
    "edad_media", "pct_18_29", "pct_30_44", "pct_45_64", "pct_65_79", "pct_80_plus", "pct_65_plus",
    "pct_mujeres", "pct_extranjeros", "pct_nacidos_extranjero", "pct_estudios_superiores",
    "pct_sin_estudios_primaria", "lat", "lon", "dist_capital_km",
    # Agente 2, ampliacion: variacion 5 anos (renta en %, extranjeros en puntos), vivienda y hogares
    "delta_renta_5y_pct", "delta_extranjeros_5y_pp", "pct_viviendas_alquiler", "pct_viviendas_propiedad",
    "tamano_medio_hogar", "pct_hogares_unipersonales",
]
EMPLEO_NUMERIC = ["tasa_paro_registrado", "parados_total", "precio_alquiler_m2", "precio_vivienda_m2",
                  "pct_autonomos_reta", "pct_afiliados_agrario"]
CHAMBERS = ("congreso", "senado")


def _is_fraction_col(c: str) -> bool:
    return c.startswith("pct_") or c.startswith("tasa_")


def _to_fraction(df: pd.DataFrame) -> pd.DataFrame:
    for c in df.columns:
        if _is_fraction_col(c) and pd.api.types.is_numeric_dtype(df[c]) and df[c].max(skipna=True) > 1.5:
            df[c] = df[c] / 100.0
    return df


def _latest(df: pd.DataFrame, key: str) -> pd.DataFrame:
    """Una fila por key con el ultimo valor NO nulo de cada columna. Los indicadores del INE no salen todos
    el mismo ano (p. ej. estudios o alquiler solo en el censo 2021, edad en el padron 2026): quedarse con la
    fila del ultimo ano dejaba esas columnas vacias. year pasa a ser el ultimo ano con algun dato."""
    if "year" in df.columns and df[key].duplicated().any():
        df = df.sort_values("year", kind="stable").groupby(key, sort=False).last().reset_index()
    return df


def column_years(df: pd.DataFrame, key: str) -> dict[str, int]:
    """Ultimo ano con algun dato no nulo por columna (para documentar el coalesce de _latest)."""
    if "year" not in df.columns:
        return {}
    cols = [c for c in df.columns if c not in (key, "year", "cumun", "prov_code")]
    years = df[cols].notna().mul(df["year"], axis=0).where(df[cols].notna())
    return {c: int(y) for c, y in years.max().items() if pd.notna(y)}


def weighted_groupby_mean(df: pd.DataFrame, cols: list[str], weight: pd.Series, by: pd.Series) -> pd.DataFrame:
    out = {}
    for c in cols:
        v = df[c].astype(float)
        w = weight.where(v.notna(), 0.0)
        num = (v.fillna(0.0) * w).groupby(by).sum()
        den = w.groupby(by).sum()
        out[c] = num / den.replace(0, np.nan)
    return pd.DataFrame(out)


def weighted_quantile_bins(values: pd.Series, weight: pd.Series, n_bins: int = 10) -> pd.Series:
    """Asigna bins 1..n con igual peso (p. ej. censo) por bin. NaN si el valor falta."""
    v = values.dropna()
    w = weight.reindex(v.index).fillna(0.0)
    order = v.sort_values(kind="mergesort").index
    cum = w.loc[order].cumsum() / max(w.sum(), 1e-12)
    bins = np.clip(np.ceil(cum.to_numpy() * n_bins), 1, n_bins).astype(int)
    return pd.Series(bins, index=order).reindex(values.index)


class Context:
    """Insumos cargados + caches de tablas por unidad territorial."""

    def __init__(self, processed_dir: Path, n_boot: int = 100, seed: int = 0):
        self.processed_dir = Path(processed_dir)
        self.n_boot = n_boot
        self.seed = seed
        self.inputs: dict[str, pd.DataFrame | None] = {}
        self.missing: list[str] = []
        self.warnings: list[str] = []
        self._cache: dict = {}
        for key, rel in FILES.items():
            p = self.processed_dir / rel
            if not p.exists():
                self.inputs[key] = None
                self.missing.append(rel)
                continue
            df = pd.read_parquet(p)
            for c, w in CODE_WIDTHS.items():
                if c in df.columns:
                    df[c] = df[c].astype("string").str.strip().str.zfill(w)
            self.inputs[key] = df
        self.upstream = {}
        for sub in ("electoral", "socioeconomic", "geo"):
            m = self.processed_dir / sub / "manifest.json"
            if m.exists():
                self.upstream[sub] = json.loads(m.read_text(encoding="utf-8"))

    # ------------------------------------------------------------------ electoral
    def _filtered(self, src: str, eid: str, scopes: tuple[str, ...],
                  chamber: str = "congreso") -> pd.DataFrame | None:
        df = self.inputs.get(src)
        if df is None or "election_id" not in df.columns:
            return None
        d = df[df["election_id"] == eid]
        if "chamber" in d.columns:
            d = d[d["chamber"] == chamber]
        elif chamber != "congreso":
            return None
        if "vote_scope" in d.columns:
            for s in scopes:
                if (d["vote_scope"] == s).any():
                    d = d[d["vote_scope"] == s]
                    break
        d = d[d[FINE_KEY[src]].notna()]
        return d if len(d) else None

    def wide(self, eid: str, level: str, scopes: tuple[str, ...] = ("resident", "total"),
             chamber: str = "congreso") -> pd.DataFrame | None:
        """Resultados de eid agregados a level ('cusec'|'cumun'|'prov_code').

        Columnas: ccaa_code, prov_code, cumun?, nombres?, censo, votantes, validos, blancos, nulos,
        v_<FAMILIA> (todas las familias), data_status, vote_scope.
        Senado: cada elector marca hasta 3 candidatos, asi que v_<FAMILIA> es el voto del candidato
        mas votado de esa familia en la unidad (votos por candidato sumados a level, luego maximo).
        """
        key = (eid, level, scopes, chamber)
        if key in self._cache:
            return self._cache[key]
        out = None
        for src in SOURCES_BY_LEVEL[level]:
            d = self._filtered(src, eid, scopes, chamber)
            if d is None:
                continue
            fine = FINE_KEY[src]
            if level == "cumun" and "cumun" not in d.columns:
                d = d.assign(cumun=d["cusec"].str[:5])
            base = d.drop_duplicates(fine)
            totals = base.groupby(level)[[c for c in TOTAL_COLS if c in base.columns]].sum()
            names = {"cusec": ("cumun", "mun_name"), "cumun": ("mun_name",), "prov_code": ()}[level]
            meta_cols = [c for c in ("ccaa_code", "prov_code", *names, "prov_name", "ccaa_name")
                         if c in base.columns and c != level]
            meta = base.drop_duplicates(level).set_index(level)[meta_cols]
            if chamber == "senado" and "candidate_id" in d.columns:
                cand = d.groupby([level, "party_family", "candidate_id"], dropna=False)["votos"].sum()
                votes = cand.groupby(level=[0, 1]).max().unstack(fill_value=0)
            else:
                votes = d.pivot_table(index=level, columns="party_family", values="votos", aggfunc="sum", fill_value=0)
            votes.columns = [f"v_{c}" for c in votes.columns]
            out = meta.join(totals).join(votes)
            vcols = [c for c in out.columns if c.startswith("v_")]
            out[vcols] = out[vcols].fillna(0)
            out["data_status"] = d["data_status"].mode().iat[0] if "data_status" in d.columns else "unknown"
            out["vote_scope"] = d["vote_scope"].iat[0] if "vote_scope" in d.columns else "unknown"
            out["source"] = src
            out.index = out.index.astype(str)
            break
        self._cache[key] = out
        return out

    def data_status(self, eid: str) -> str | None:
        for level in ("prov_code", "cumun", "cusec"):
            w = self.wide(eid, level)
            if w is not None:
                return str(w["data_status"].iat[0])
        return None

    # ------------------------------------------------------------------ socioeconomico
    def socio_cusec(self) -> pd.DataFrame | None:
        if "socio_cusec" in self._cache:
            return self._cache["socio_cusec"]
        parts = []
        for key in ("demo", "renta"):
            df = self.inputs.get(key)
            if df is None:
                continue
            self._cache.setdefault("socio_years", {})[key] = column_years(df, "cusec")
            df = _latest(df, "cusec")
            keep = [c for c in df.columns if c in SOCIO_NUMERIC or c in ("cusec", "poblacion_total")]
            part = df[keep].set_index("cusec")
            if "year" in df.columns:
                part[f"year_{key}"] = df.set_index("cusec")["year"]
            parts.append(part)
        if not parts:
            self._cache["socio_cusec"] = None
            return None
        s = parts[0]
        for p in parts[1:]:
            s = s.join(p, how="outer")
        geo = self.inputs.get("geo")
        if geo is not None:
            g = geo.drop_duplicates("cusec").set_index("cusec")
            s = s.join(g[[c for c in ("area_km2", "lat", "lon", "dist_capital_km", "tipo_entorno") if c in g.columns]],
                       how="left")
        s.index = s.index.astype(str)
        s = _to_fraction(s)
        if "pct_65_plus" not in s.columns and {"pct_65_79", "pct_80_plus"} <= set(s.columns):
            s["pct_65_plus"] = s["pct_65_79"] + s["pct_80_plus"]
        s["cumun"] = s.index.str[:5]
        s["prov_code"] = s.index.str[:2]
        self._cache["socio_cusec"] = s
        return s

    def socio(self, level: str) -> pd.DataFrame | None:
        """Variables socioeconomicas y geograficas a level ('cusec'|'cumun'|'prov_code')."""
        key = ("socio", level)
        if key in self._cache:
            return self._cache[key]
        s = self.socio_cusec()
        out = None
        if s is not None:
            if level == "cusec":
                out = s.copy()
            else:
                pop = s["poblacion_total"].fillna(0) if "poblacion_total" in s.columns else pd.Series(1.0, index=s.index)
                num = [c for c in s.columns if c in SOCIO_NUMERIC]
                out = weighted_groupby_mean(s, num, pop, s[level])
                out["poblacion_total"] = pop.groupby(s[level]).sum()
                if "area_km2" in s.columns:
                    out["area_km2"] = s["area_km2"].groupby(s[level]).sum(min_count=1)
                if level == "cumun":
                    out["prov_code"] = out.index.str[:2]
                if level == "cumun" and "tipo_entorno" in s.columns:  # regla municipal: todas las secciones comparten valor
                    out["tipo_entorno"] = s["tipo_entorno"].groupby(s[level]).agg(
                        lambda x: x.mode().iat[0] if x.notna().any() else None)
        emp = self.inputs.get("empleo")
        if emp is not None and level in ("cusec", "cumun", "prov_code"):
            self._cache.setdefault("socio_years", {})["empleo"] = column_years(emp, "cumun")
            e = _to_fraction(_latest(emp, "cumun").set_index("cumun")[[c for c in EMPLEO_NUMERIC if c in emp.columns]].copy())
            e.index = e.index.astype(str)
            if level == "prov_code":
                if out is not None and "poblacion_total" in out.columns:
                    popm = self.socio("cumun")["poblacion_total"].reindex(e.index).fillna(0)
                else:
                    popm = pd.Series(1.0, index=e.index)
                e = weighted_groupby_mean(e, [c for c in e.columns if c != "parados_total"], popm, e.index.str[:2])
            if out is None:
                out = e.copy() if level == "cumun" else None
            elif level == "cusec":
                out = out.join(e, on="cumun")
            else:
                out = out.join(e)
        if out is not None:
            if {"poblacion_total", "area_km2"} <= set(out.columns):
                out["densidad_hab_km2"] = out["poblacion_total"] / out["area_km2"].where(out["area_km2"] > 0)
            out.index = out.index.astype(str)
        self._cache[key] = out
        return out

    # ------------------------------------------------------------------ granularidad
    def detect(self, elections: tuple[str, ...], need_socio: bool) -> dict | None:
        """Maxima granularidad comun disponible entre elections (+ INE si need_socio)."""
        key = ("detect", elections, need_socio)
        if key in self._cache:
            return self._cache[key]
        reasons = []
        result = None
        for unit in ("cusec", "cumun"):
            wides = {e: self.wide(e, unit) for e in elections}
            absent = [e for e, w in wides.items() if w is None]
            if absent:
                reasons.append(f"sin resultados a nivel {unit} para {', '.join(absent)}")
                continue
            codes = None
            for w in wides.values():
                codes = set(w.index) if codes is None else codes & set(w.index)
            if need_socio:
                s = self.socio(unit)
                if s is None:
                    reasons.append(f"sin datos INE a nivel {unit}")
                    continue
                codes &= set(s.index)
            coverage = {e: float(w.loc[list(codes), "censo"].sum() / max(w["censo"].sum(), 1)) for e, w in wides.items()}
            if min(coverage.values()) < MIN_COVERAGE and unit == "cusec":
                reasons.append(f"cobertura comun a nivel cusec insuficiente ({min(coverage.values()):.1%} < {MIN_COVERAGE:.0%})")
                continue
            result = {
                "unit": unit,
                "elections": list(elections),
                "n_units": len(codes),
                "coverage_censo": {e: round(v, 4) for e, v in coverage.items()},
                "with_ine": need_socio,
                "fallback_reasons": reasons,
                "codes": sorted(codes),
            }
            break
        self._cache[key] = result
        return result

    def available_elections(self) -> tuple[str, ...]:
        return tuple(e for e in ELECTIONS if any(self.wide(e, lv) is not None for lv in ("cusec", "cumun", "prov_code")))


def public_info(info: dict | None) -> dict | None:
    """Info de granularidad sin la lista de codigos (para manifest y JSON)."""
    if info is None:
        return None
    return {k: v for k, v in info.items() if k != "codes"}


def category_counts(w: pd.DataFrame) -> pd.DataFrame:
    """Votos por las 11 categorias canonicas; suman ~censo (OTROS = otros + blanco + nulo)."""
    out = pd.DataFrame(index=w.index)
    for p in PARTIES:
        out[p] = w[f"v_{p}"].astype(float) if f"v_{p}" in w.columns else 0.0
    out["OTROS"] = (w["votantes"] - out[PARTIES].sum(axis=1)).clip(lower=0)
    out["ABSTENCION"] = (w["censo"] - w["votantes"]).clip(lower=0)
    return out


def valid_shares(w: pd.DataFrame) -> pd.DataFrame:
    """Porcentaje (fraccion) sobre votos validos por partido principal + SUMAR_PODEMOS + OTROS y participacion."""
    validos = w["validos"].astype(float).where(w["validos"] > 0)
    out = pd.DataFrame(index=w.index)
    for p in PARTIES:
        out[p] = (w[f"v_{p}"] if f"v_{p}" in w.columns else 0.0) / validos
    out["SUMAR_PODEMOS"] = out["SUMAR"].fillna(0) + out["PODEMOS"].fillna(0)
    out["OTROS"] = 1 - out[PARTIES].sum(axis=1)
    out["PARTICIPACION"] = w["votantes"] / w["censo"].where(w["censo"] > 0)
    return out
