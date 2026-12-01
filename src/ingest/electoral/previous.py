"""Reutiliza la ingesta publicada antes (ELECTORAL_PREVIOUS_DIR) cuando la ejecucion en vivo
no consigue una convocatoria/camara, o la consigue con menos detalle que la ya guardada.

Caso tipico: GitHub Actions, donde Interior y la web del 29N responden 403 a las IPs de Azure.
Se sustituye el grupo (convocatoria, camara) entero, en todas las tablas, para no mezclar fuentes.
"""

from __future__ import annotations

import json
from pathlib import Path

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from .parties import party_family

LEVEL_RANK = {None: -1, "provincia": 0, "municipio": 1, "seccion": 2, "mesa": 3}
STATUS_RANK = {None: -1, "provisional": 0, "definitive": 1}
# Del nivel mas fino al mas grueso.
LEVEL_FILES = [("mesa", "results_mesa.parquet"), ("seccion", "results_seccion.parquet"),
               ("municipio", "results_municipio.parquet"),
               ("provincia", "results_provincia.parquet")]


def group_profile(tables: dict[str, pa.Table]) -> dict[tuple, dict]:
    """{(election_id, chamber): {"finest_level", "data_status"}} a partir de las tablas."""
    out: dict[tuple, dict] = {}
    for level, name in reversed(LEVEL_FILES):  # de grueso a fino: el ultimo que aparece gana
        t = tables.get(name)
        if t is None or t.num_rows == 0:
            continue
        keys = t.select(["election_id", "chamber", "data_status"]).group_by(
            ["election_id", "chamber", "data_status"]).aggregate([]).to_pylist()
        for k in keys:
            p = out.setdefault((k["election_id"], k["chamber"]), {"data_status": None})
            p["finest_level"] = level
            if STATUS_RANK[k["data_status"]] > STATUS_RANK[p["data_status"]]:
                p["data_status"] = k["data_status"]
    return out


def _rank(p: dict | None) -> tuple:
    p = p or {}
    return LEVEL_RANK[p.get("finest_level")], STATUS_RANK[p.get("data_status")]


def _conform(t: pa.Table, schema: pa.Schema) -> pa.Table:
    arrays = [t[f.name].cast(f.type) if f.name in t.column_names else pa.nulls(t.num_rows, f.type)
              for f in schema]
    return pa.Table.from_arrays(arrays, schema=schema)


def _mask(t: pa.Table, groups: list[tuple]) -> pa.ChunkedArray:
    m = pc.equal(t["election_id"], "\x00")  # todo falso
    for eid, chamber in groups:
        m = pc.or_(m, pc.and_(pc.equal(t["election_id"], eid), pc.equal(t["chamber"], chamber)))
    return pc.fill_null(m, False)


def _refamily(t: pa.Table, live_fam: dict, prev_names: dict) -> pa.Table:
    """Recalcula party_family con las reglas actuales: familia del mapeo en vivo si existe; si
    no, party_family(sigla, nombre); si las reglas dan OTROS se conserva la anterior (pudo venir
    de la agrupacion oficial de Interior, que no se guarda en la release)."""
    if t.num_rows == 0:
        return t
    cache: dict[tuple, str] = {}
    out = []
    for raw, name, old in zip(t["party_raw"].to_pylist(), t["party_name"].to_pylist(),
                              t["party_family"].to_pylist()):
        key = (raw, name, old)
        if key not in cache:
            fam = live_fam.get(raw) or party_family(raw, name or prev_names.get(raw))
            cache[key] = fam if fam != "OTROS" or not old else old
        out.append(cache[key])
    i = t.schema.get_field_index("party_family")
    return t.set_column(i, t.schema.field(i), pa.array(out, pa.string()))


def load_previous(prev_dir: Path) -> tuple[dict[str, pa.Table], dict]:
    tables = {}
    for _, name in LEVEL_FILES + [(None, "party_mapping.parquet")]:
        if (prev_dir / name).is_file():
            tables[name] = pq.read_table(prev_dir / name)
    manifest = {}
    mf = prev_dir / "manifest.json"
    if mf.is_file():
        manifest = json.loads(mf.read_text(encoding="utf-8"))
    return tables, manifest


def merge_previous(live: dict[str, pa.Table], coverage: list[dict], prev_dir: Path,
                   expected: list[tuple]) -> tuple[dict[str, pa.Table], list[dict], list[dict]]:
    """Devuelve (tablas, coverage, preservados). `live` incluye party_mapping.parquet.
    `expected`: grupos (election_id, chamber) que esta ejecucion debia producir."""
    prev, manifest = load_previous(prev_dir)
    if not prev:
        return live, coverage, []
    live_p, prev_p = group_profile(live), group_profile(prev)
    preserved = []
    for g in expected:
        if g in prev_p and _rank(prev_p[g]) > _rank(live_p.get(g)):
            preserved.append({
                "election_id": g[0], "chamber": g[1],
                "live_finest_level": (live_p.get(g) or {}).get("finest_level"),
                "live_data_status": (live_p.get(g) or {}).get("data_status"),
                "previous_finest_level": prev_p[g]["finest_level"],
                "previous_data_status": prev_p[g]["data_status"],
                "previous_generated_at": manifest.get("generated_at"),
                "reason": "la ejecucion en vivo no obtuvo este grupo o lo obtuvo con menos "
                          "detalle (p. ej. HTTP 403 a IPs de GitHub Actions)",
            })
    if not preserved:
        return live, coverage, []
    groups = [(p["election_id"], p["chamber"]) for p in preserved]
    pm = live["party_mapping.parquet"]
    live_fam = dict(zip(pm["party_raw"].to_pylist(), pm["party_family"].to_pylist()))
    prev_names = {}
    if "party_mapping.parquet" in prev:
        ppm = prev["party_mapping.parquet"]
        prev_names = dict(zip(ppm["party_raw"].to_pylist(), ppm["party_name"].to_pylist()))
    out = {}
    for _, name in LEVEL_FILES:
        t = live[name]
        keep = t.filter(pc.invert(_mask(t, groups)))
        parts = [keep]
        if name in prev:
            old_rows = _conform(prev[name].filter(_mask(prev[name], groups)), t.schema)
            parts.append(_refamily(old_rows, live_fam, prev_names))
        out[name] = pa.concat_tables(parts)
    if "party_mapping.parquet" in prev:
        old = _refamily(_conform(prev["party_mapping.parquet"], pm.schema), live_fam, prev_names)
        used = set()
        for _, name in LEVEL_FILES:
            used |= set(pc.unique(out[name]["party_raw"]).to_pylist())
        extra = old.filter(pc.and_(pc.invert(pc.is_in(old["party_raw"], pm["party_raw"])),
                                   pc.is_in(old["party_raw"], pa.array(sorted(
                                       u for u in used if u is not None), pa.string()))))
        pm = pa.concat_tables([pm, extra])
    out["party_mapping.parquet"] = pm
    prev_cov = {(c["election_id"], c["chamber"]): c for c in manifest.get("coverage", [])}
    new_cov = []
    for c in coverage:
        g = (c["election_id"], c["chamber"])
        if g in groups:
            c = {**prev_cov.get(g, {"election_id": g[0], "chamber": g[1],
                                    "finest_level": prev_p[g]["finest_level"],
                                    "data_status": prev_p[g]["data_status"],
                                    "unit_source": None, "province_source": None}),
                 "preserved_from_previous_release": True}
        new_cov.append(c)
    return out, new_cov, preserved
