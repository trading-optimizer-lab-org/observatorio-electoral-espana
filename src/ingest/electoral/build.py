"""Normalizacion y agregacion a las tablas del contrato (mesa, seccion, municipio, provincia)."""

from __future__ import annotations

import pyarrow as pa
import pyarrow.compute as pc

from .common import CCAA, NUM_COLS, PROVINCIAS, ccaa_of
from .model import UNIT_FIELDS, ProvinceBatch, UnitBatch
from .parties import normalize_text

PARTY_COLS = ["party_code", "party_raw", "party_name", "candidate_id", "candidate_name"]
BASE_COLS = ["election_id", "chamber", "data_status", "vote_scope", "ccaa_code", "prov_code",
             "cumun", "dist_code", "cusec"]
TAIL_COLS = NUM_COLS + ["party_raw", "party_family", "votos", "party_name", "candidate_id",
                        "candidate_name", "source"]
LEVEL_KEYS = {
    "mesa": ["prov_code", "cumun", "dist_code", "cusec", "mesa_code"],
    "seccion": ["prov_code", "cumun", "dist_code", "cusec"],
    "municipio": ["prov_code", "cumun"],
}
INT_COLS = set(NUM_COLS) | {"votos", "escanos_oficiales", "cera_votos"}


def schema_for(level: str) -> pa.Schema:
    cols = list(BASE_COLS)
    if level == "mesa":
        cols.append("mesa_code")
    if level == "municipio":
        cols.append("mun_name")
    cols += TAIL_COLS
    if level == "provincia":
        cols += ["prov_name", "ccaa_name", "escanos_oficiales", "cera_votos"]
    return pa.schema([(c, pa.int64() if c in INT_COLS else pa.string()) for c in cols])


def empty_table(level: str) -> pa.Table:
    return schema_for(level).empty_table()


UNIT_SCHEMA = pa.schema([(c, pa.int64() if c in NUM_COLS else pa.string())
                         for c in UNIT_FIELDS])
VOTE_SCHEMA = pa.schema([(c, pa.int64() if c == "votos" else pa.string())
                         for c in ["unit_id", *PARTY_COLS, "votos"]])


def _units_table(batch: UnitBatch) -> pa.Table:
    t = pa.table({c: batch.units[c] for c in UNIT_FIELDS}, schema=UNIT_SCHEMA)
    return t.filter(pc.is_valid(t["unit_id"]))


def _votes_table(batch: UnitBatch) -> pa.Table:
    t = pa.table({k: batch.votes[k] for k in VOTE_SCHEMA.names}, schema=VOTE_SCHEMA)
    return t.filter(pc.is_valid(t["unit_id"]))


def _sum(table: pa.Table, keys: list[str], cols: list[str]) -> pa.Table:
    agg = table.group_by(keys, use_threads=False).aggregate([(c, "sum") for c in cols])
    return agg.rename_columns([c[:-4] if c.endswith("_sum") else c for c in agg.column_names])


def aggregate(batch: UnitBatch, level: str) -> pa.Table:
    """Tabla larga (unidad x candidatura) al nivel pedido. Solo voto residente."""
    keys = LEVEL_KEYS[level]
    units = _units_table(batch)
    for k in keys:
        units = units.filter(pc.is_valid(units[k]))
    if units.num_rows == 0:
        return empty_table(level)
    votes = _votes_table(batch).join(units.select(["unit_id", *keys]), "unit_id",
                                     join_type="inner")
    if level == "mesa":
        out = votes.drop_columns(["unit_id"]).join(units.drop_columns(["unit_id"]), keys)
    else:
        u = _sum(units.select(keys + NUM_COLS), keys, NUM_COLS)
        v = _sum(votes.select(keys + PARTY_COLS + ["votos"]), keys + PARTY_COLS, ["votos"])
        out = v.join(u, keys)
    return finish(out, batch.election_id, batch.chamber, batch.data_status, "resident",
                  batch.source, level, batch.mun_names)


def finish(table: pa.Table, election_id, chamber, data_status, vote_scope, source, level,
           mun_names=None, families=None) -> pa.Table:
    n = table.num_rows
    cols = {c: table[c] for c in table.column_names}
    const = {"election_id": election_id, "chamber": chamber, "data_status": data_status,
             "vote_scope": vote_scope, "source": source}
    for k, v in const.items():
        cols[k] = pa.array([v] * n, pa.string())
    prov = cols["prov_code"].to_pylist()
    cols["ccaa_code"] = pa.array([ccaa_of(p) for p in prov], pa.string())
    raws = cols["party_raw"].to_pylist()
    fam = families or FAMILIES
    cols["party_family"] = pa.array([fam.get(r, "OTROS") for r in raws], pa.string())
    names = cols["party_name"].to_pylist() if "party_name" in cols else [None] * n
    cols["party_name"] = pa.array(
        [NAMES.get(r, nm) if (nm is None or BAD_CHAR in nm) else nm for r, nm in zip(raws, names)],
        pa.string())
    if level == "municipio":
        mnames = mun_names or {}
        cols["mun_name"] = pa.array([mnames.get(c) for c in cols["cumun"].to_pylist()],
                                    pa.string())
    if level == "provincia":
        cols["prov_name"] = pa.array([PROVINCIAS.get(p, (None,))[0] for p in prov], pa.string())
        cols["ccaa_name"] = pa.array([CCAA.get(ccaa_of(p)) for p in prov], pa.string())
    schema = schema_for(level)
    arrays = [cols[f.name].cast(f.type) if f.name in cols else pa.nulls(n, f.type)
              for f in schema]
    return pa.Table.from_arrays(arrays, schema=schema)


# Mapa party_raw -> familia, que run.py rellena antes de construir tablas.
FAMILIES: dict[str, str] = {}
NAMES: dict[str, str] = {}
BAD_CHAR = chr(0xFFFD)  # caracter de sustitucion: denominaciones con tildes perdidas


def province_table(pb: ProvinceBatch | None, ub: UnitBatch | None) -> tuple[pa.Table, str]:
    """Tabla provincial con escanos y votos CERA. Devuelve (tabla, metodo_cera)."""
    if pb is None or not pb.rows:
        if ub is None:
            return empty_table("provincia"), "sin datos"
        return _province_from_units(ub), "no disponible (agregado de voto residente)"
    resident = _resident_by_prov(ub) if ub is not None else {}
    pb_rows = reconcile_siglas(pb.rows, {(p, raw) for p, raw, _ in resident}) if resident else pb.rows
    method = "no disponible"
    if ub is not None and ub.cera_votes:
        method = "directo (filas CERA de Interior, municipio 999)"
    elif pb.vote_scope == "total" and resident:
        method = "diferencia: total provincial definitivo - suma de unidades residentes"
    rows = []
    for r in pb_rows:
        key = (r["prov_code"], r["party_raw"], r.get("candidate_id"))
        cera = None
        if ub is not None and ub.cera_votes:
            cera = ub.cera_votes.get(key, 0)
        elif pb.vote_scope == "total" and resident:
            cera = r["votos"] - resident.get(key, 0)
        rows.append({**{k: r.get(k) for k in ["prov_code", *NUM_COLS, "party_raw", "party_name",
                                               "candidate_id", "candidate_name", "votos"]},
                     "cumun": None, "escanos_oficiales": r.get("escanos"), "cera_votos": cera})
    t = pa.Table.from_pylist(rows)
    return finish(t, pb.election_id, pb.chamber, pb.data_status, pb.vote_scope, pb.source,
                  "provincia"), method


def reconcile_siglas(rows: list[dict], known: set[tuple]) -> list[dict]:
    """Alinea las siglas de la fuente provincial con las de la fuente por unidades de la misma
    provincia. Reglas, en orden: igual; igual sin mayusculas ni tildes; unico tramo comun al
    partir la sigla larga por ' - ' (p. ej. 'ECP' <-> 'SUMAR - ECP'). Sin coincidencia unica,
    se deja la sigla original."""
    by_prov: dict[str, list[str]] = {}
    for prov, raw in known:
        if raw:
            by_prov.setdefault(prov, []).append(raw)
    out = []
    for r in rows:
        cands = by_prov.get(r["prov_code"], [])
        raw = r["party_raw"]
        target = raw if raw in cands else _match_sigla(raw, cands)
        out.append({**r, "party_raw": target or raw})
    return out


def _match_sigla(raw: str, cands: list[str]) -> str | None:
    n = normalize_text(raw)
    exact = [c for c in cands if normalize_text(c) == n]
    if len(exact) == 1:
        return exact[0]
    parts = lambda s: {p.strip() for p in normalize_text(s).split(" - ")}  # noqa: E731
    token = [c for c in cands if n in parts(c) or normalize_text(c) in parts(raw)]
    return token[0] if len(token) == 1 else None


def official_casing(ub: UnitBatch, official: set[str]) -> None:
    """Sustituye en `ub` cada sigla por la forma oficial que coincide sin mayusculas ni tildes
    (el espejo pollspaindata las trae en mayusculas). Solo coincidencias unicas."""
    index: dict[str, list[str]] = {}
    for o in official:
        index.setdefault(normalize_text(o), []).append(o)
    fix = {}
    for raw in set(ub.votes["party_raw"]):
        hits = index.get(normalize_text(raw), [])
        if raw and raw not in official and len(hits) == 1:
            fix[raw] = hits[0]
    if not fix:
        return
    ub.votes["party_raw"] = [fix.get(r, r) for r in ub.votes["party_raw"]]
    ub.cera_votes = {(p, fix.get(r, r), c): v for (p, r, c), v in ub.cera_votes.items()}
    ub.parties = [{**e, "party_raw": fix.get(e.get("party_raw"), e.get("party_raw"))}
                  for e in ub.parties]


def _resident_by_prov(ub: UnitBatch) -> dict:
    prov_of = dict(zip(ub.units["unit_id"], ub.units["prov_code"]))
    out: dict = {}
    for uid, raw, cid, v in zip(ub.votes["unit_id"], ub.votes["party_raw"],
                                ub.votes["candidate_id"], ub.votes["votos"]):
        key = (prov_of.get(uid), raw, cid)
        out[key] = out.get(key, 0) + (v or 0)
    return out


def _province_from_units(ub: UnitBatch) -> pa.Table:
    keys = ["prov_code"]
    units = _units_table(ub)
    units = units.filter(pc.is_valid(units["prov_code"]))
    u = _sum(units.select(keys + NUM_COLS), keys, NUM_COLS)
    party = ["party_raw", "party_name", "candidate_id", "candidate_name"]
    votes = _votes_table(ub).join(units.select(["unit_id", "prov_code"]), "unit_id")
    v = _sum(votes.select(keys + party + ["votos"]), keys + party, ["votos"])
    return finish(v.join(u, keys), ub.election_id, ub.chamber, ub.data_status, "resident",
                  ub.source, "provincia")
