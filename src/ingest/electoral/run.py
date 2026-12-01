"""Pipeline de ingesta electoral: python -m ingest.electoral.run --output-dir data/processed/electoral

Todo se descarga a memoria; no se escribe ningun fichero crudo ni ZIP en disco.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import os
from pathlib import Path

import pyarrow as pa

from . import build, difusion_29n, mirrors, previous
from .common import ELECTIONS, http_get, new_client, sha256_file, write_parquet
from .infoelectoral_dat import parse_mesa_zip
from .parties import build_mapping

log = logging.getLogger("ingest.electoral")

INTERIOR_ZIP = [
    "https://infoelectoral.interior.gob.es/estaticos/docxl/apliextr/{tipo}{y}{m}_MESA.zip",
    "https://infoelectoral.interior.gob.es/estaticos/docxl/apliext/{tipo}{y}{m}_MESA.zip",
]
ELECTION_DATES = {"2023_07_23_GEN": dt.date(2023, 7, 23), "2026_11_29_GEN": dt.date(2026, 11, 29)}
OUTPUTS = {"mesa": "results_mesa.parquet", "seccion": "results_seccion.parquet",
           "municipio": "results_municipio.parquet", "provincia": "results_provincia.parquet"}


class Attempts:
    """Registro de cada fuente probada (para manifest.json)."""

    def __init__(self):
        self.items: list[dict] = []

    def run(self, label: str, url, fn):
        try:
            out = fn()
            self.items.append({"source": label, "url": url, "status": "ok"})
            return out
        except Exception as exc:
            log.warning("Fuente %s fallida: %s", label, exc)
            self.items.append({"source": label, "url": url, "status": "failed",
                               "error": f"{type(exc).__name__}: {exc}"[:300]})
            return None


SKIP_INTERIOR_ZIP = False  # --no-interior-zip: fuerza las fuentes alternativas (pruebas)


def _interior_zip(client, att, election_id, chamber, status):
    if SKIP_INTERIOR_ZIP:
        return None, None
    meta = ELECTIONS[election_id]
    tipo = "02" if chamber == "congreso" else "03"
    for tpl in INTERIOR_ZIP:
        url = tpl.format(tipo=tipo, y=meta["year"], m=meta["month"])
        got = att.run("infoelectoral_zip", url, lambda u=url: parse_mesa_zip(
            http_get(client, u, timeout=300).content, election_id, chamber, status,
            f"infoelectoral:{u}"))
        if got:
            return got
    return None, None


def _fetch_all(client, urls: dict) -> dict:
    return {k: http_get(client, u, timeout=300).content for k, u in urls.items()}


def ingest_2023(client, att) -> list[dict]:
    eid = "2023_07_23_GEN"
    out = []
    for chamber in ("congreso", "senado"):
        ub, pb = _interior_zip(client, att, eid, chamber, "definitive")
        if ub is None and chamber == "congreso":
            urls = mirrors.pollspain_urls("2023", "07")
            ub = att.run("pollspaindata_github", urls["votes"], lambda: mirrors.parse_pollspain(
                _fetch_all(client, urls), eid, "pollspaindata (GitHub, transcripcion DAT Interior)"))
        if ub is None and chamber == "congreso":
            url = mirrors.SAGE_URL.format(y="2023")
            ub = att.run("sage_elections", url, lambda: mirrors.parse_sage(
                http_get(client, url, timeout=300).content, eid, "SAGE Elections"))
        if pb is None:
            url = mirrors.INTERIOR_XLSX[chamber]
            pb = att.run("interior_xlsx_circunscripcion", url, lambda: mirrors.parse_interior_xlsx(
                http_get(client, url).content, chamber, eid, ELECTION_DATES[eid],
                f"Interior descargas.interior.gob.es ({url.rsplit('/', 1)[-1]})"))
        out.append({"election_id": eid, "chamber": chamber, "units": ub, "province": pb})
    return out


def ingest_2026(client, att, difusion_raw) -> tuple[list[dict], dict]:
    eid = "2026_11_29_GEN"
    out, extra = [], {}
    api_batches, coverage = {}, {}
    if difusion_raw is not None:
        api_batches, coverage = difusion_29n.build_batches(
            difusion_raw, eid, f"difusion oficial 29N ({difusion_raw.get('host')}/backend-difu)")
        extra["difusion_config_version"] = difusion_raw["config"].get("version")
        extra["difusion_source_flag"] = difusion_raw["config"].get("source")
        extra["mesa_download_links"] = difusion_29n.mesa_download_links(difusion_raw["config"])
        extra["coverage_by_province"] = coverage
    for chamber in ("congreso", "senado"):
        ub, pb = _interior_zip(client, att, eid, chamber, "definitive")
        api_ub, api_pb = api_batches.get(chamber, (None, None))
        if ub is None:
            ub = api_ub
        if pb is None:
            url = mirrors.INTERIOR_XLSX[chamber]
            pb = att.run("interior_xlsx_circunscripcion", url, lambda: mirrors.parse_interior_xlsx(
                http_get(client, url).content, chamber, eid, ELECTION_DATES[eid],
                f"Interior descargas.interior.gob.es ({url.rsplit('/', 1)[-1]})"))
        if pb is None:
            pb = api_pb
        out.append({"election_id": eid, "chamber": chamber, "units": ub, "province": pb})
    return out, extra


def fetch_difusion(client, att):
    api = difusion_29n.Difusion29N(client)
    raw = att.run("difusion_29n_api", difusion_29n.HOSTS[0] + difusion_29n.API, api.fetch)
    if raw is not None:
        raw["host"] = api.host
        raw["n_calls"] = len(api.calls)
    return raw


def party_entries(groups: list[dict], difusion_raw) -> list[dict]:
    entries = []
    if difusion_raw is not None:  # catalogo oficial: nombres con tildes y colores
        catalog = difusion_raw.get("catalog_full") or {}
        for eleccion in (2, 3):
            for conv in ("07-23", "11-26"):
                for p in difusion_29n.party_catalog(catalog, eleccion, conv).values():
                    entries.append({"party_raw": p["siglas"], "party_name": p["nombre"],
                                    "color": p.get("color"), "group_sigla": p.get("group_sigla"),
                                    "group_name": p.get("group_name")})
    for g in groups:
        for b in (g["units"], g["province"]):
            if b is not None:
                entries += b.parties
                if hasattr(b, "votes"):
                    entries += [{"party_raw": r, "party_name": n}
                                for r, n in set(zip(b.votes["party_raw"], b.votes["party_name"]))]
                else:
                    entries += [{"party_raw": r["party_raw"], "party_name": r["party_name"]}
                                for r in b.rows]
    return entries


def build_tables(groups: list[dict]) -> tuple[dict, list[dict]]:
    tables = {lv: [] for lv in OUTPUTS}
    coverage = []
    for g in groups:
        ub, pb = g["units"], g["province"]
        levels = []
        if ub is not None:
            lvls = ["mesa", "seccion", "municipio"] if ub.level == "mesa" else ["municipio"]
            for lv in lvls:
                t = build.aggregate(ub, lv)
                tables[lv].append(t)
                levels.append({"level": lv, "rows": t.num_rows})
        prov, cera_method = build.province_table(pb, ub)
        tables["provincia"].append(prov)
        prov_rows = prov.to_pylist()
        levels.append({"level": "provincia", "rows": prov.num_rows})
        coverage.append({
            "election_id": g["election_id"], "chamber": g["chamber"],
            "data_status": (ub or pb).data_status if (ub or pb) else None,
            "unit_source": ub.source if ub else None,
            "province_source": pb.source if pb else None,
            "province_vote_scope": pb.vote_scope if pb else "resident",
            "finest_level": ub.level if ub else ("provincia" if pb else None),
            "n_units": ub.n_units if ub else 0,
            "cera_method": cera_method, "levels": levels,
            "escanos_total": sum(r["escanos_oficiales"] or 0 for r in prov_rows),
            "provincias_total_distinto_de_unidades_mas_cera": _inconsistent(prov_rows, ub),
        })
    return tables, coverage


def _inconsistent(prov_rows: list[dict], ub) -> list[str]:
    """Provincias donde el total provincial != suma de unidades residentes + CERA directo."""
    if ub is None or not ub.cera_votes:
        return []
    resident = build._resident_by_prov(ub)
    return sorted({r["prov_code"] for r in prov_rows if r["cera_votos"] is not None and
                   r["votos"] != resident.get((r["prov_code"], r["party_raw"], r["candidate_id"]), 0)
                   + r["cera_votos"]})


def limitations(coverage: list[dict], extra_2026: dict) -> list[str]:
    out = []
    for c in coverage:
        tag = f"{c['election_id']} {c['chamber']}"
        if c["finest_level"] is None:
            out.append(f"{tag}: ninguna fuente respondio; sin datos.")
        elif c["finest_level"] != "mesa":
            out.append(f"{tag}: maxima desagregacion disponible = {c['finest_level']}; "
                       "sin mesa ni seccion censal (fuentes por mesa bloqueadas o no publicadas).")
        if c["data_status"] == "provisional":
            out.append(f"{tag}: resultados provisionales del escrutinio de la noche electoral; "
                       "sin voto CERA (cera_votos nulo, vote_scope=resident). Se convertiran en "
                       "definitivos cuando Interior publique el escrutinio general.")
        if c["unit_source"] and "SAGE" in c["unit_source"]:
            out.append(f"{tag}: SAGE no trae blancos ni nulos por mesa (columnas nulas).")
        if c.get("provincias_total_distinto_de_unidades_mas_cera"):
            out.append(f"{tag}: en {c['provincias_total_distinto_de_unidades_mas_cera']} el total "
                       "provincial oficial no es igual a mesas + CERA (correcciones del escrutinio "
                       "general que Interior no refleja por mesa); se publican ambos tal cual.")
        if c["province_source"] and "Senado.xlsx" in c["province_source"]:
            out.append(f"{tag}: la hoja oficial del Senado suma {c['escanos_total']} escanos "
                       "(en 2023 la propia hoja da 207, uno menos que los 208 electos).")
        if c["chamber"] == "senado":
            out.append(f"{tag}: Senado en filas por candidato (candidate_id); los votos de un "
                       "partido no deben sumarse entre sus candidatos (cada elector vota hasta 3).")
    if extra_2026 and not extra_2026.get("mesa_download_links"):
        out.append("2026_11_29_GEN: la web oficial de difusion no publica aun ficheros de "
                   "'Resultados de mesa' (grupo vacio en /web/getConfig); por eso no hay "
                   "results_mesa ni results_seccion del 29N.")
    out.append("party_family: armonizacion por reglas sobre la sigla oficial y la agrupacion "
               "oficial de Interior; FRENTE_AMPLIO (2026) no se fusiona con SUMAR (2023).")
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--output-dir", default="data/processed/electoral")
    ap.add_argument("--only", choices=["2023", "2026"], default=None)
    ap.add_argument("--no-interior-zip", action="store_true",
                    help="no intentar los ZIP de infoelectoral (prueba de las alternativas)")
    args = ap.parse_args(argv)
    global SKIP_INTERIOR_ZIP
    SKIP_INTERIOR_ZIP = args.no_interior_zip
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    out_dir = Path(args.output_dir)
    att = Attempts()
    client = new_client()
    difusion_raw = fetch_difusion(client, att)
    groups, extra = [], {}
    if args.only in (None, "2023"):
        groups += ingest_2023(client, att)
    if args.only in (None, "2026"):
        g26, extra = ingest_2026(client, att, difusion_raw if args.only != "2023" else None)
        groups += g26
    official = {e["party_raw"] for e in party_entries([], difusion_raw)}
    for g in groups:
        if g["units"] is not None and official:
            build.official_casing(g["units"], official)
    mapping = build_mapping(party_entries(groups, difusion_raw))
    build.FAMILIES.update({m["party_raw"]: m["party_family"] for m in mapping})
    build.NAMES.update({m["party_raw"]: m["party_name"] for m in mapping})
    tables, coverage = build_tables(groups)
    final = {}
    for level, name in OUTPUTS.items():
        parts = [t for t in tables[level] if t.num_rows]
        final[name] = pa.concat_tables(parts) if parts else build.empty_table(level)
    final["party_mapping.parquet"] = pa.Table.from_pylist(mapping, schema=pa.schema(
        [(c, pa.string()) for c in ("party_raw", "party_family", "party_name", "color_hex")]))
    preserved = []
    prev_dir = os.environ.get("ELECTORAL_PREVIOUS_DIR")
    if prev_dir and Path(prev_dir).is_dir():
        final, coverage, preserved = previous.merge_previous(
            final, coverage, Path(prev_dir), [(g["election_id"], g["chamber"]) for g in groups])
        for p in preserved:
            log.warning("Preservado de la release anterior: %s %s (%s)", p["election_id"],
                        p["chamber"], p["previous_finest_level"])
    files = {}
    for name, t in final.items():
        write_parquet(t, out_dir / name)
        files[name] = t.num_rows
    manifest = {
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "pipeline": "ingest.electoral.run",
        "parquet": {"compression": "zstd", "level": 9},
        "sources": att.items,
        "coverage": coverage,
        "difusion_29n": extra,
        "files": {n: {"rows": r, "sha256": sha256_file(out_dir / n)} for n, r in files.items()},
        "preserved_from_previous_release": preserved,
        "limitations": limitations(coverage, extra) + [
            f"{p['election_id']} {p['chamber']}: filas tomadas de la release anterior "
            f"({p['previous_generated_at']}); en vivo: {p['live_finest_level'] or 'sin datos'}."
            for p in preserved],
        "raw_files_on_disk": "ninguno (descarga en memoria)",
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2),
                                           encoding="utf-8")
    log.info("Escrito %s: %s", out_dir, files)
    return 0 if any(c["finest_level"] for c in coverage) else 1


if __name__ == "__main__":
    raise SystemExit(main())
