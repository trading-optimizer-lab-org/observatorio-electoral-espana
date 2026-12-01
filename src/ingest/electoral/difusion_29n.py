"""Cliente de la difusion oficial de resultados del 29N (Ministerio del Interior).

Web: https://resultados.29neleccionesgenerales.es (SPA). La API JSON vive en /backend-difu y
responde 403 (CloudFront) a clientes sin User-Agent de navegador.

Endpoints verificados el 2026-12-01:
- /web/getConfig: version, "source" ("pro" = provisional) y carpetas de descarga.
- /nomenclator/getNomenclator: ambitos (nivel 30 provincia, 70 isla, 90 municipio...).
- /nomenclator/getPartidosColorAgrup: catalogo de candidaturas, agrupacion y color.
- /scope/data/getScopeData/{scopeId}/{orden}/{eleccion}/1/1/90: provincia + todos sus municipios.
  orden/eleccion: Congreso 1/2, Senado 2/3. Cada cifra viene como {"pro": n, "def": n}.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from .common import http_get, norm_cumun, norm_prov
from .model import ProvinceBatch, UnitBatch

HOSTS = ["https://resultados.29neleccionesgenerales.es",
         "https://resultados.29neleccionesgenerales.com"]
API = "/backend-difu"
CHAMBERS = {"congreso": {"orden": 1, "eleccion": 2}, "senado": {"orden": 2, "eleccion": 3}}
CONVOCATORIA = "11-26"


def val(x, src: str):
    """Extrae la cifra de la fuente elegida ('pro'|'def') de un campo {"pro","def"}."""
    if isinstance(x, dict):
        v = x.get(src)
        return x.get("pro") if v is None else v
    return x


def status_of(config: dict) -> tuple[str, str]:
    src = "def" if config.get("source") == "def" else "pro"
    return src, ("definitive" if src == "def" else "provisional")


def province_scopes(nomenclator: dict, eleccion: int) -> dict[str, dict]:
    """{prov_code: {"scope": id, "islands": [ids]}} a partir del nomenclator."""
    amb = next(a for a in nomenclator["amb"] if a["elec"] == eleccion)["ambitos"]
    by_index = {x["i"]: x for x in amb}
    out = {}
    for x in amb:
        if x["l"] == 30:
            out[norm_prov(x["co"])] = {"scope": x["c"], "islands": []}
    for x in amb:
        if x["l"] == 70:
            parents = [p for lv in x.get("p", []) if lv["l"] == 30 for p in lv["p"]]
            for i in parents:
                prov = norm_prov(by_index[i]["co"])
                if prov in out:
                    out[prov]["islands"].append(x["c"])
    return out


def party_catalog(catalog: dict, eleccion: int, conv: str = CONVOCATORIA) -> dict[str, dict]:
    for e in catalog.get("elecciones", []):
        if e["eleccion"] == eleccion and conv in e["convocatoria"]:
            partidos = e["convocatoria"][conv]["partidos"]
            for p in partidos.values():
                head = partidos.get(p.get("agrupacion")) or p
                p["group_sigla"], p["group_name"] = head["siglas"], head["nombre"]
            return partidos
    return {}


def _party_entries(escrutinio: dict, chamber: str, cat: dict, src: str):
    """Genera (party_code, party_raw, party_name, candidate_id, candidate_name, votos, escanos)."""
    for p in (escrutinio or {}).get("partidos") or []:
        code = str(p.get("codigo"))
        if code in ("00", "0", "None"):
            continue
        info = cat.get(code, {})
        raw, name = info.get("siglas") or code, info.get("nombre")
        if chamber == "senado" and p.get("candidatos"):
            for c in p["candidatos"]:
                full = " ".join(x for x in (c.get("nombre"), c.get("apellido1"),
                                            c.get("apellido2")) if x)
                yield (code, raw, name, c.get("codigo"), full, val(c.get("votos"), src) or 0,
                       1 if c.get("cargo") else 0)
        else:
            yield (code, raw, name, None, None, val(p.get("votos"), src) or 0,
                   val(p.get("cargos"), src) or 0)


def _totals(esc: dict, src: str) -> dict:
    blancos = val(esc.get("votosBlancos"), src)
    nulos = val(esc.get("votosNulos"), src)
    return {"censo": val(esc.get("censoNocheEscrutado"), src),
            "votantes": val(esc.get("votosTotales"), src),
            "validos": val(esc.get("votosValidos"), src), "blancos": blancos, "nulos": nulos}


def circunscription(scope: dict) -> str:
    """Codigo de la circunscripcion de un ambito: el propio si lo es; si no, el padre marcado
    isCircuns=1 (isla en el Senado de Baleares y Canarias; provincia en el resto). Desde la
    LO 2/2026 Ibiza y Formentera son circunscripciones distintas: 209 senadores electos."""
    if scope.get("isCircuns") == 1:
        return str(scope.get("codigo"))
    for p in scope.get("padres") or []:
        if p.get("isCircuns") == 1:
            return str(p.get("codigo"))
    return str(scope.get("codigo"))


def _cid(circ: str, cid):
    # El codigo de candidato de la API se repite entre islas: se cualifica con la circunscripcion.
    return f"{circ}:{cid}" if cid else None


def parse_province_payload(payload: dict, chamber: str, cat: dict, src: str,
                           batch: UnitBatch, prov_rows: list, island_payloads=()) -> dict:
    """Anade municipios a `batch` y filas provinciales a `prov_rows`. Devuelve cobertura."""
    scope = payload["scope"]
    prov = norm_prov(scope["codigo"])
    esc = scope.get("escrutinio") or {}
    for m in payload.get("mapa") or []:
        mesc = m.get("escrutinio") or {}
        cumun = norm_cumun(m["codigo"])
        if not cumun:
            continue
        circ = circunscription(m)
        batch.mun_names[cumun] = m.get("nombre")
        batch.add_unit(unit_id=cumun, prov_code=prov, cumun=cumun, **_totals(mesc, src))
        for code, raw, name, cid, cname, votos, _ in _party_entries(mesc, chamber, cat, src):
            batch.add_vote(unit_id=cumun, party_code=code, party_raw=raw, party_name=name,
                           candidate_id=_cid(circ, cid), candidate_name=cname, votos=votos)
    sources = [(scope, esc)]
    if chamber == "senado" and not any(p.get("candidatos") for p in esc.get("partidos") or []):
        sources = [(ip.get("scope") or {}, (ip.get("scope") or {}).get("escrutinio") or {})
                   for ip in island_payloads]
    totals = _totals(esc, src)
    merged: dict[tuple, dict] = {}
    for sc, e in sources:
        circ = circunscription(sc)
        for code, raw, name, cid, cname, votos, escanos in _party_entries(e, chamber, cat, src):
            key = (raw, _cid(circ, cid))
            row = merged.setdefault(key, {"prov_code": prov, "party_raw": raw,
                                          "party_name": name, "candidate_id": key[1],
                                          "candidate_name": cname, "votos": 0, "escanos": 0,
                                          **totals})
            row["votos"] += votos
            row["escanos"] += escanos
    prov_rows.extend(merged.values())
    return {"prov_code": prov, "municipios": len(payload.get("mapa") or []),
            "mesas": scope.get("numMesas"),
            "mesas_escrutadas": val(esc.get("mesasEscrutadas"), src),
            "pct_escrutado": val(esc.get("porcMesasEscrutadas"), src)}


class Difusion29N:
    def __init__(self, client, host: str | None = None):
        self.client = client
        self.host = host
        self.calls: list[str] = []

    def get(self, path: str) -> dict:
        hosts = [self.host] if self.host else HOSTS
        last = None
        for h in hosts:
            url = h + API + path
            try:
                r = http_get(self.client, url)
                self.host = h
                self.calls.append(url)
                return r.json()
            except Exception as exc:
                last = exc
        raise last

    def fetch(self, workers: int = 8) -> dict:
        config = self.get("/web/getConfig")
        nomen = self.get("/nomenclator/getNomenclator")
        catalog = self.get("/nomenclator/getPartidosColorAgrup")
        src, status = status_of(config)
        out = {"config": config, "src": src, "data_status": status, "chambers": {},
               "catalog_full": catalog}
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for chamber, ids in CHAMBERS.items():
                scopes = province_scopes(nomen, ids["eleccion"])
                base = f"/scope/data/getScopeData/{{}}/{ids['orden']}/{ids['eleccion']}/1"
                provs = dict(zip(scopes, pool.map(
                    lambda s: self.get(base.format(s["scope"]) + "/1/90"), scopes.values())))
                islands = {}
                if chamber == "senado":
                    for prov, s in scopes.items():
                        islands[prov] = list(pool.map(
                            lambda c: self.get(base.format(c) + "/0"), s["islands"]))
                out["chambers"][chamber] = {"provinces": provs, "islands": islands,
                                            "catalog": party_catalog(catalog, ids["eleccion"])}
        return out


def build_batches(raw: dict, election_id: str, source: str):
    """Convierte la descarga completa en UnitBatch (municipios) + ProvinceBatch por camara."""
    src, status = raw["src"], raw["data_status"]
    result, coverage = {}, {}
    for chamber, data in raw["chambers"].items():
        cat = data["catalog"]
        ub = UnitBatch(election_id, chamber, status, source, "municipio")
        rows: list = []
        cov = [parse_province_payload(p, chamber, cat, src, ub, rows,
                                      data["islands"].get(prov, ()))
               for prov, p in sorted(data["provinces"].items())]
        scope = "total" if status == "definitive" else "resident"
        pb = ProvinceBatch(election_id, chamber, status, source, scope, rows)
        parties = [{"party_raw": p["siglas"], "party_name": p["nombre"], "color": p.get("color"),
                    "group_sigla": p.get("group_sigla"), "group_name": p.get("group_name")}
                   for p in cat.values()]
        ub.parties = pb.parties = parties
        result[chamber] = (ub, pb)
        coverage[chamber] = cov
    return result, coverage


def mesa_download_links(config: dict) -> list[str]:
    """Enlaces publicados en el grupo 'Resultados de mesa' (vacio a 2026-12-01)."""
    out = []
    for g in (config.get("downloads") or {}).get("groups", []):
        if g.get("id") == "resultados":
            origin = (config.get("downloads") or {}).get("origin", HOSTS[0])
            out += [origin + link["path"] for link in g.get("links", []) if link.get("path")]
    return out
