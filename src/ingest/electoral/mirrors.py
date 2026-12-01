"""Fuentes alternativas a los ZIP de Interior.

- pollspaindata (GitHub, dadosdelaplace/pollspaindata): transcripcion en Parquet de los ficheros
  05/09/10/03 de Interior del Congreso 23J, por mesa y con las filas CERA (municipio 999).
- SAGE Elections (storage.googleapis.com/sage-archive): votos por mesa del Congreso 23J. No trae
  blancos ni nulos.
- Hojas oficiales de Interior en descargas.interior.gob.es (datos.gob.es E00003801): resultados
  definitivos por circunscripcion, con CERA y escanos.
"""

from __future__ import annotations

import datetime as dt
import io
import re

import pyarrow.parquet as pq

from .common import mesa_code, norm_cumun, norm_cusec, norm_dist, norm_prov
from .model import ProvinceBatch, UnitBatch
from .parties import normalize_text

POLLSPAIN_BASE = "https://raw.githubusercontent.com/dadosdelaplace/pollspaindata/main/inst/extdata/"
POLLSPAIN_FILES = {
    "candidacies": "raw_candidacies_congress_{y}_{m}.parquet",
    "votes": "raw_candidacies_poll_congress_{y}_{m}.parquet",
    "stations": "raw_poll_stations_congress_{y}_{m}.parquet",
    "muns": "raw_mun_data_congress_{y}_{m}.parquet",
}
SAGE_URL = "https://storage.googleapis.com/sage-archive/parquet_files/Spain/SAGE_Spain_{y}.parquet"
INTERIOR_XLSX = {
    "congreso": "https://descargas.interior.gob.es/datasets/resultados_electorales/Elecciones-Congreso.xlsx",
    "senado": "https://descargas.interior.gob.es/datasets/resultados_electorales/Elecciones-Senado.xlsx",
}


def pollspain_urls(year: str, month: str) -> dict[str, str]:
    return {k: POLLSPAIN_BASE + v.format(y=year, m=month) for k, v in POLLSPAIN_FILES.items()}


def _rows(data: bytes) -> list[dict]:
    return pq.read_table(io.BytesIO(data)).to_pylist()


def _ids(prov, mun, dist, sec, mesa) -> dict:
    cumun = norm_cumun(prov, mun)
    cusec = norm_cusec(cumun, dist, sec)
    return {"prov_code": norm_prov(prov), "cumun": cumun, "dist_code": norm_dist(cumun, dist),
            "cusec": cusec, "mesa_code": mesa_code(cusec, sec, mesa)}


def _n(x) -> int:
    return int(x) if x is not None else 0


def parse_pollspain(blobs: dict[str, bytes], election_id: str, source: str) -> UnitBatch:
    batch = UnitBatch(election_id, "congreso", "definitive", source, "mesa")
    cands = {r["id_candidacies"]: r for r in _rows(blobs["candidacies"])}
    for r in cands.values():
        head = cands.get(r.get("id_candidacies_nat")) or r
        batch.parties.append({"party_raw": r["abbrev_candidacies"],
                              "party_name": r["name_candidacies"],
                              "group_sigla": head["abbrev_candidacies"],
                              "group_name": head["name_candidacies"]})
    for r in _rows(blobs["stations"]):
        if r["cod_INE_mun"] == "999":
            continue
        ids = _ids(r["cod_INE_prov"], r["cod_INE_mun"], r["cod_mun_district"], r["cod_sec"],
                   r["cod_poll_station"])
        blancos, nulos, cand = _n(r["blank_ballots"]), _n(r["invalid_ballots"]), _n(r["party_ballots"])
        batch.add_unit(unit_id=ids["mesa_code"], **ids, censo=_n(r["census_counting"]),
                       votantes=blancos + nulos + cand, validos=blancos + cand,
                       blancos=blancos, nulos=nulos)
    for r in _rows(blobs["votes"]):
        c = cands.get(r["id_candidacies"], {})
        sigla = c.get("abbrev_candidacies") or r["id_candidacies"]
        if r["cod_INE_mun"] == "999":
            key = (norm_prov(r["cod_INE_prov"]), sigla, None)
            batch.cera_votes[key] = batch.cera_votes.get(key, 0) + _n(r["ballots"])
            continue
        ids = _ids(r["cod_INE_prov"], r["cod_INE_mun"], r["cod_mun_district"], r["cod_sec"],
                   r["cod_poll_station"])
        batch.add_vote(unit_id=ids["mesa_code"], party_code=r["id_candidacies"], party_raw=sigla,
                       party_name=c.get("name_candidacies"), votos=_n(r["ballots"]))
    if "muns" in blobs:
        for r in _rows(blobs["muns"]):
            batch.mun_names[norm_cumun(r["cod_INE_prov"], r["cod_INE_mun"])] = r["mun"]
    return batch


def parse_sage(data: bytes, election_id: str, source: str) -> UnitBatch:
    """SAGE: una fila por mesa y partido. Sin blancos/nulos: se dejan nulos (None)."""
    batch = UnitBatch(election_id, "congreso", "definitive", source, "mesa")
    table = pq.read_table(io.BytesIO(data), columns=[
        "NAME2_b", "NAME3_b", "NAME4", "NAME6", "NAME7", "election_type", "party", "party_b",
        "votes", "reg"])
    seen = set()
    for r in table.to_pylist():
        if "lower" not in (r["election_type"] or "").lower():
            continue
        ids = _ids(r["NAME2_b"], r["NAME3_b"], r["NAME4"], r["NAME6"], r["NAME7"])
        if not ids["mesa_code"]:
            continue
        if ids["mesa_code"] not in seen:
            seen.add(ids["mesa_code"])
            batch.add_unit(unit_id=ids["mesa_code"], **ids, censo=_n(r["reg"]))
        batch.add_vote(unit_id=ids["mesa_code"], party_raw=r["party_b"] or r["party"],
                       party_name=r["party"], votos=_n(r["votes"]))
    return batch


_LABEL = re.compile(r"^(VOTOS|ESCANOS) \((.*)\)$")


def split_party_label(label: str) -> tuple[str, str]:
    """'PARTIDO POPULAR - PP' -> ('PARTIDO POPULAR', 'PP'); quita sufijos ' - CO_CAND n'."""
    inner = re.sub(r" - CO_CAND \d+$", "", label.strip())
    if " - " in inner:
        name, sigla = inner.rsplit(" - ", 1)
        return name.strip(), sigla.strip()
    return inner, inner


def parse_interior_xlsx(data: bytes, chamber: str, election_id: str, date: dt.date,
                        source: str, data_status: str = "definitive") -> ProvinceBatch:
    import openpyxl

    wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True)
    ws = wb.worksheets[0]
    header, provs = None, {}
    totals: dict[str, dict] = {}
    parties: dict[tuple, dict] = {}
    for row in ws.iter_rows(values_only=True):
        if header is None:
            if row and row[0] == "Fecha":
                header = row
                for i, h in enumerate(row):
                    m = re.match(r"^(\d{1,2}) - ", str(h or ""))
                    if m:
                        provs[i] = norm_prov(m.group(1))
            continue
        when = row[0]
        if not isinstance(when, (dt.datetime, dt.date)):
            continue
        when = when.date() if isinstance(when, dt.datetime) else when
        if (when.year, when.month) != (date.year, date.month):
            continue
        _accumulate(normalize_text(row[3]), str(row[3]), row, provs, totals, parties)
    wb.close()
    if header is None:
        raise ValueError("Hoja de Interior sin cabecera 'Fecha'")
    batch = ProvinceBatch(election_id, chamber, data_status, source, "total")
    for (prov, sigla), p in parties.items():
        t = totals.get(prov, {})
        if p["votos"] == 0 and p["escanos"] == 0:
            continue
        batch.rows.append({"prov_code": prov, "party_raw": sigla, "party_name": p["name"],
                           "candidate_id": None, "candidate_name": None,
                           "votos": p["votos"], "escanos": p["escanos"], **t})
    batch.parties = [{"party_raw": s, "party_name": p["name"]} for (_, s), p in parties.items()]
    if not batch.rows:
        raise ValueError(f"Sin filas para {date} en la hoja de Interior")
    return batch


_TOTAL_KEYS = {"ELECTORES": "censo", "VOTANTES": "votantes", "VOTOS VALIDOS": "validos",
               "VOTOS NULOS": "nulos", "VOTOS EN BLANCO": "blancos"}


def _accumulate(desc: str, raw_desc: str, row, provs, totals, parties) -> None:
    if desc in _TOTAL_KEYS:
        for i, prov in provs.items():
            totals.setdefault(prov, {})[_TOTAL_KEYS[desc]] = _n(row[i])
        return
    m = _LABEL.match(desc)
    if not m:
        return
    raw_inner = raw_desc[raw_desc.index("(") + 1:raw_desc.rindex(")")]
    name, sigla = split_party_label(raw_inner)
    field = "votos" if m.group(1) == "VOTOS" else "escanos"
    for i, prov in provs.items():
        p = parties.setdefault((prov, sigla), {"name": name, "votos": 0, "escanos": 0})
        p[field] += _n(row[i])
