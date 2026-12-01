"""Parser de los ficheros oficiales de ancho fijo de Interior (ZIP *_MESA.zip).

Nombres: nnxxaamm.DAT (nn = tipo de fichero, xx = 02 Congreso / 03 Senado, aamm = ano y mes).
Posiciones (base 1) segun FICHEROS.doc de Interior, contrastadas con rOpenSpain/infoelectoral.
Codificacion: ISO-8859-1.
"""

from __future__ import annotations

import io
import zipfile

from .common import mesa_code, norm_cumun, norm_cusec, norm_dist, norm_prov
from .model import ProvinceBatch, UnitBatch

LAYOUTS = {
    "03": {"tipo": (1, 2), "anno": (3, 4), "mes": (7, 2), "codigo": (9, 6), "siglas": (15, 50),
           "denominacion": (65, 150), "cab_prov": (215, 6), "cab_ccaa": (221, 6),
           "cab_nac": (227, 6)},
    "04": {"tipo": (1, 2), "anno": (3, 4), "mes": (7, 2), "vuelta": (9, 1), "prov": (10, 2),
           "dist_electoral": (12, 1), "senador": (13, 3), "codigo": (16, 6), "orden": (22, 3),
           "tipo_candidato": (25, 1), "nombre": (26, 25), "apellido1": (51, 25),
           "apellido2": (76, 25), "electo": (120, 1)},
    "05": {"tipo": (1, 2), "vuelta": (9, 1), "ccaa": (10, 2), "prov": (12, 2), "mun": (14, 3),
           "dist": (17, 2), "nombre": (19, 100), "dist_electoral": (119, 1), "mesas": (137, 5),
           "censo_ine": (142, 8), "censo": (150, 8), "blancos": (190, 8), "nulos": (198, 8),
           "candidaturas": (206, 8)},
    "06": {"tipo": (1, 2), "vuelta": (9, 1), "prov": (10, 2), "mun": (12, 3), "dist": (15, 2),
           "codigo": (17, 6), "votos": (23, 8), "electos": (31, 3)},
    "07": {"tipo": (1, 2), "vuelta": (9, 1), "ccaa": (10, 2), "prov": (12, 2),
           "dist_electoral": (14, 1), "nombre": (15, 50), "mesas": (73, 5), "censo_ine": (78, 8),
           "censo": (86, 8), "blancos": (126, 8), "nulos": (134, 8), "candidaturas": (142, 8),
           "escanos": (150, 6)},
    "08": {"tipo": (1, 2), "vuelta": (9, 1), "ccaa": (10, 2), "prov": (12, 2),
           "dist_electoral": (14, 1), "codigo": (15, 6), "votos": (21, 8), "electos": (29, 5)},
    "09": {"tipo": (1, 2), "vuelta": (9, 1), "ccaa": (10, 2), "prov": (12, 2), "mun": (14, 3),
           "dist": (17, 2), "seccion": (19, 4), "mesa": (23, 1), "censo_ine": (24, 7),
           "censo": (31, 7), "blancos": (66, 7), "nulos": (73, 7), "candidaturas": (80, 7)},
    "10": {"tipo": (1, 2), "vuelta": (9, 1), "ccaa": (10, 2), "prov": (12, 2), "mun": (14, 3),
           "dist": (17, 2), "seccion": (19, 4), "mesa": (23, 1), "codigo": (24, 6),
           "votos": (30, 7)},
}
NUMERIC = {"censo_ine", "censo", "blancos", "nulos", "candidaturas", "votos", "electos",
           "escanos", "mesas", "orden"}


def parse_line(line: str, kind: str) -> dict:
    out = {}
    for name, (start, length) in LAYOUTS[kind].items():
        raw = line[start - 1:start - 1 + length]
        if name in NUMERIC:
            raw = raw.strip()
            out[name] = int(raw) if raw.isdigit() else 0
        elif name == "seccion":
            out[name] = raw  # se conserva el 4o caracter (subseccion)
        else:
            out[name] = raw.strip()
    return out


def iter_records(data: bytes, kind: str):
    for line in data.decode("latin-1").splitlines():
        if line.strip():
            yield parse_line(line, kind)


def find_members(zf: zipfile.ZipFile, chamber_code: str) -> dict[str, bytes]:
    """Devuelve {tipo_fichero: bytes} buscando nn{chamber_code}aamm.DAT en cualquier carpeta."""
    out = {}
    for name in zf.namelist():
        base = name.rsplit("/", 1)[-1].upper()
        if base.endswith(".DAT") and len(base) == 12 and base[2:4] == chamber_code:
            out[base[:2]] = zf.read(name)
    return out


def _candidatures(raw03: bytes) -> dict[str, dict]:
    cands = {r["codigo"]: r for r in iter_records(raw03, "03")}
    for r in cands.values():
        head = cands.get(r["cab_nac"]) or r
        r["group_sigla"], r["group_name"] = head["siglas"], head["denominacion"]
    return cands


def _senators(raw04: bytes, cands: dict) -> dict[str, dict]:
    out = {}
    for r in iter_records(raw04, "04"):
        key = r["prov"] + r["dist_electoral"] + r["senador"]
        name = " ".join(x for x in (r["nombre"], r["apellido1"], r["apellido2"]) if x)
        out[key] = {"party_code": r["codigo"], "candidate_name": name,
                    "electo": r["electo"].upper() == "S"}
    return out


def _resolve(code: str, chamber: str, cands: dict, senators: dict) -> dict:
    if chamber == "senado":
        sen = senators.get(code, {})
        party_code = sen.get("party_code")
        cand = cands.get(party_code, {})
        return {"party_code": party_code, "party_raw": cand.get("siglas") or code,
                "party_name": cand.get("denominacion"), "candidate_id": code,
                "candidate_name": sen.get("candidate_name")}
    cand = cands.get(code, {})
    return {"party_code": code, "party_raw": cand.get("siglas") or code,
            "party_name": cand.get("denominacion"), "candidate_id": None, "candidate_name": None}


def parse_mesa_zip(zip_bytes: bytes, election_id: str, chamber: str, data_status: str,
                   source: str) -> tuple[UnitBatch, ProvinceBatch | None]:
    chamber_code = "02" if chamber == "congreso" else "03"
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        files = find_members(zf, chamber_code)
    for needed in ("03", "09", "10"):
        if needed not in files:
            raise ValueError(f"ZIP sin fichero {needed}{chamber_code}*.DAT")
    if chamber == "senado" and "04" not in files:
        raise ValueError("ZIP de Senado sin fichero 04 (candidatos)")
    cands = _candidatures(files["03"])
    senators = _senators(files["04"], cands) if chamber == "senado" else {}
    batch = UnitBatch(election_id, chamber, data_status, source, "mesa")
    batch.parties = [{"party_raw": c["siglas"], "party_name": c["denominacion"],
                      "group_sigla": c["group_sigla"], "group_name": c["group_name"]}
                     for c in cands.values()]
    _load_mesas(batch, files["09"], files["10"], chamber, cands, senators)
    if "05" in files:
        for r in iter_records(files["05"], "05"):
            if r["dist"] == "99":
                batch.mun_names[norm_cumun(r["prov"], r["mun"])] = r["nombre"]
    prov = None
    if "07" in files and "08" in files:
        prov = _load_provinces(files["07"], files["08"], election_id, chamber, data_status,
                               source, cands, senators)
        prov.parties = batch.parties
    return batch, prov


def mesa_ids(r: dict) -> dict:
    prov = norm_prov(r["prov"])
    cumun = norm_cumun(r["prov"], r["mun"])
    cusec = norm_cusec(cumun, r["dist"], r["seccion"])
    return {"prov_code": prov, "cumun": cumun, "dist_code": norm_dist(cumun, r["dist"]),
            "cusec": cusec, "mesa_code": mesa_code(cusec, r["seccion"], r["mesa"])}


def _load_mesas(batch, raw09, raw10, chamber, cands, senators) -> None:
    for r in iter_records(raw09, "09"):
        if r["mun"] == "999" or r["prov"] == "99":
            continue  # CERA: no es territorial; sus votos se recogen desde el fichero 10
        ids = mesa_ids(r)
        validos = r["blancos"] + r["candidaturas"]
        batch.add_unit(unit_id=ids["mesa_code"], **ids, censo=r["censo"],
                       votantes=validos + r["nulos"], validos=validos,
                       blancos=r["blancos"], nulos=r["nulos"])
    cera: dict[str, dict] = {}  # prov -> distrito -> {clave: votos}
    for r in iter_records(raw10, "10"):
        res = _resolve(r["codigo"], chamber, cands, senators)
        if r["mun"] == "999":
            if r["prov"] != "99":
                key = (norm_prov(r["prov"]), res["party_raw"], res["candidate_id"])
                d = cera.setdefault(key[0], {}).setdefault(r["dist"], {})
                d[key] = d.get(key, 0) + r["votos"]
            continue
        batch.add_vote(unit_id=mesa_ids(r)["mesa_code"], votos=r["votos"], **res)
    # En provincias insulares el CERA llega por isla (distrito electoral) y repetido como total
    # provincial (09): se usa el desglose por isla si existe, para no contarlo dos veces.
    for dists in cera.values():
        islands = [v for k, v in dists.items() if k != "09"]
        for part in islands or [dists.get("09", {})]:
            for key, v in part.items():
                batch.cera_votes[key] = batch.cera_votes.get(key, 0) + v


def _provincial_records(raw: bytes, kind: str) -> list[dict]:
    """Filas de ambito provincial: la de total provincial (distrito electoral 9) si existe;
    si no (circunscripciones insulares del Senado), las de sus distritos electorales."""
    nine: dict[str, list] = {}
    other: dict[str, list] = {}
    for r in iter_records(raw, kind):
        prov = norm_prov(r["prov"])
        if prov is None or r["prov"] == "99":
            continue
        (nine if r["dist_electoral"] == "9" else other).setdefault(prov, []).append(r)
    out = []
    for prov in set(nine) | set(other):
        out.extend(nine.get(prov) or other.get(prov, []))
    return out


def _load_provinces(raw07, raw08, election_id, chamber, data_status, source, cands, senators):
    batch = ProvinceBatch(election_id, chamber, data_status, source, "total")
    totals: dict[str, dict] = {}
    for r in _provincial_records(raw07, "07"):
        t = totals.setdefault(norm_prov(r["prov"]),
                              {"censo": 0, "blancos": 0, "nulos": 0, "candidaturas": 0})
        for k in t:
            t[k] += r[k]
    votes: dict[tuple, dict] = {}
    for r in _provincial_records(raw08, "08"):
        prov = norm_prov(r["prov"])
        res = _resolve(r["codigo"], chamber, cands, senators)
        v = votes.setdefault((prov, res["party_raw"], res["candidate_id"]),
                             {**res, "votos": 0, "escanos": 0})
        v["votos"] += r["votos"]
        v["escanos"] += r["electos"]
    for (prov, _, _), v in votes.items():
        t = totals.get(prov)
        if not t:
            continue
        validos = t["blancos"] + t["candidaturas"]
        batch.rows.append({"prov_code": prov, "party_raw": v["party_raw"],
                           "party_name": v["party_name"], "candidate_id": v["candidate_id"],
                           "candidate_name": v["candidate_name"], "votos": v["votos"],
                           "escanos": v["escanos"], "censo": t["censo"],
                           "votantes": validos + t["nulos"], "validos": validos,
                           "blancos": t["blancos"], "nulos": t["nulos"]})
    return batch
