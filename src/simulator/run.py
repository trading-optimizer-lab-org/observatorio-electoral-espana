"""python -m simulator.run

Lee results_provincia.parquet, comprueba que el motor reproduce los escaños
oficiales de 2023 y 2026 y escribe web/site_data/simulator_base.json.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from simulator import dhondt
from simulator.tables import (
    MAJORITIES, PROVINCES, SEATS_BY_ELECTION, SOURCES, SINGLE_MEMBER,
    island_of, senate_circunscripciones,
)

ROOT = Path(__file__).resolve().parents[2]
ELECTORAL = ROOT / "data" / "processed" / "electoral"

# Escaños oficiales 2023 por familia (JEC, BOE-A-2023-18907). Solo referencia nacional.
OFFICIAL_NATIONAL_2023 = {"PP": 137, "PSOE": 121, "VOX": 33, "SUMAR": 31, "ERC": 7, "JUNTS": 7,
                          "EH_BILDU": 6, "PNV": 5, "BNG": 1, "CC": 1, "UPN": 1}

STAT_COLS = ("censo", "votantes", "validos", "blancos", "nulos")


def _read_parquet(path: Path) -> list[dict]:
    import pyarrow.parquet as pq
    return pq.read_table(path).to_pylist()


def _national_key(raw: str, family: str | None) -> str:
    return family if family and family != "OTROS" else raw


def _pick_scope(rows: list[dict]) -> tuple[list[dict], str]:
    scopes = {r.get("vote_scope") for r in rows}
    if "total" in scopes:
        return [r for r in rows if r.get("vote_scope") == "total"], "total"
    if {"resident", "cera"} <= scopes:
        return [r for r in rows if r.get("vote_scope") in ("resident", "cera")], "resident+cera"
    return rows, ",".join(sorted(str(s) for s in scopes))


def _pick_scope_by_election(rows: list[dict]) -> list[dict]:
    """_pick_scope por separado en cada eleccion: cada una puede traer un vote_scope distinto."""
    out = []
    for eid in sorted({r.get("election_id") for r in rows}, key=str):
        out += _pick_scope([r for r in rows if r.get("election_id") == eid])[0]
    return out


def group_circunscripciones(rows: list[dict], key_fn) -> dict:
    """Agrupa filas en {(election_id, circ_id): datos de la circunscripcion}."""
    out: dict = {}
    stats_seen = set()
    for r in rows:
        circ = key_fn(r)
        if circ is None:
            continue
        k = (r["election_id"], circ)
        c = out.setdefault(k, {"votes": defaultdict(int), "cand": defaultdict(int), "family": {},
                               "official": defaultdict(int),
                               "has_official": False, "stats": defaultdict(int), "status": set()})
        party = r["party_raw"]
        c["votes"][party] += int(r.get("votos") or 0)
        if r.get("candidate_id") is not None:  # Senado: votos por candidato
            c["cand"][(party, str(r["candidate_id"]))] += int(r.get("votos") or 0)
        c["family"][party] = r.get("party_family")
        c["status"].add(r.get("data_status"))
        if r.get("escanos_oficiales") is not None:
            c["has_official"] = True
            c["official"][party] += int(r["escanos_oficiales"])
        unit = (k, r.get("vote_scope"), r.get("cumun"), r.get("prov_code"))
        if unit not in stats_seen:  # las columnas de totales se repiten en cada fila de partido
            stats_seen.add(unit)
            for col in STAT_COLS:
                c["stats"][col] += int(r.get(col) or 0)
    return out


def build_congreso(eid: str, circs: dict) -> dict:
    seats_table = SEATS_BY_ELECTION[eid]
    out_circs, mismatches = [], []
    nat_votes, nat_seats, nat_official = defaultdict(int), defaultdict(int), defaultdict(int)
    alt_prov = {"sainte_lague": defaultdict(int), "threshold_0": defaultdict(int), "threshold_5": defaultdict(int)}
    blank_total, has_official = 0, True
    for prov in sorted(PROVINCES):
        c = circs.get((eid, prov))
        if c is None:
            mismatches.append({"prov_code": prov, "error": "sin datos"})
            continue
        votes, n, blank = dict(c["votes"]), seats_table[prov], c["stats"]["blancos"]
        an = dhondt.seat_analysis(votes, n, blank, prov_code=prov)
        has_official &= c["has_official"]
        if c["has_official"] and sum(c["official"].values()) != n:
            mismatches.append({"prov_code": prov, "error": f"escaños oficiales suman {sum(c['official'].values())}, tabla {n}"})
        for p in votes:
            if c["has_official"] and an["seats"][p] != c["official"].get(p, 0):
                mismatches.append({"prov_code": prov, "party_raw": p, "dhondt": an["seats"][p],
                                   "official": c["official"].get(p, 0)})
            key = _national_key(p, c["family"].get(p))
            nat_votes[key] += votes[p]
            nat_seats[key] += an["seats"][p]
            nat_official[key] += c["official"].get(p, 0)
        thr = 0 if prov in SINGLE_MEMBER else None
        for name, kw in (("sainte_lague", {"method": "sainte_lague", "threshold": 0.03 if thr is None else 0}),
                         ("threshold_0", {"threshold": 0}),
                         ("threshold_5", {"threshold": 0.05 if thr is None else 0})):
            for p, s in dhondt.allocate(votes, n, blank, **kw).seats.items():
                alt_prov[name][_national_key(p, c["family"].get(p))] += s
        blank_total += blank
        out_circs.append({
            "prov_code": prov, "prov_name": PROVINCES[prov][0], "ccaa_code": PROVINCES[prov][1],
            "seats": n, "blancos": blank, **{k: c["stats"][k] for k in ("censo", "votantes", "nulos")},
            "validos": an["valid"], "data_status": sorted(s for s in c["status"] if s),
            "parties": [{"party_raw": p, "party_family": c["family"].get(p), "votes": v,
                         "seats": an["seats"][p], "seats_official": c["official"].get(p) if c["has_official"] else None}
                        for p, v in sorted(votes.items(), key=lambda kv: -kv[1])],
            **{k: an[k] for k in ("threshold_votes", "tie_by_lot", "last_seat", "next_quotient",
                                  "last_seat_margin", "marginal", "wasted_votes")},
        })
    nat_votes, nat_seats = dict(nat_votes), dict(nat_seats)
    alternatives = {k: dict(v) for k, v in alt_prov.items()}
    for t in (0, 3, 5):
        alternatives[f"single_constituency_{t}"] = dhondt.allocate(nat_votes, 350, blank_total, t / 100).seats
    for k, seats in alternatives.items():
        alternatives[k] = {"seats": {p: s for p, s in seats.items() if s},
                           "gallagher": round(dhondt.gallagher(nat_votes, seats), 4)}
    wasted = sum(v for c in out_circs for v in c["wasted_votes"].values())
    total_votes = sum(nat_votes.values())
    official_seats = {k: v for k, v in nat_official.items() if v} if has_official else None
    return {
        "seats_total": sum(seats_table[p] for p in PROVINCES), "seats_source": SOURCES[eid],
        "circunscripciones": out_circs,
        "national": {
            "votes": nat_votes, "blancos": blank_total, "seats": {p: s for p, s in nat_seats.items() if s},
            "seats_official": official_seats,
            "votes_per_seat": {p: round(v, 1) for p, v in dhondt.votes_per_seat(nat_votes, nat_seats).items() if v},
            "wasted_votes": wasted, "wasted_pct": round(100 * wasted / total_votes, 3) if total_votes else None,
            "gallagher": round(dhondt.gallagher(nat_votes, nat_seats), 4),
        },
        "alternatives": alternatives,
        "majorities": dhondt.majorities(nat_seats),
        "coalitions_176": dhondt.minimal_winning_coalitions(nat_seats, MAJORITIES["absoluta"]),
        "validation": {"official_available": has_official, "matches_official": has_official and not mismatches,
                       "mismatches": mismatches},
    }


def build_senado(eid: str, circs: dict, source: str) -> dict:
    out, mismatches, totals = [], [], defaultdict(int)
    for sc in senate_circunscripciones(eid):
        c = circs.get((eid, sc["id"]))
        if c is None:
            out.append({**sc, "available": False})
            continue
        if c["cand"]:  # exacto: ganan los candidatos mas votados (art. 166.1.b)
            votes = defaultdict(int)
            for (p, _), v in c["cand"].items():
                votes[p] = max(votes[p], v)
            seats = {p: 0 for p in votes}
            for (p, _), _v in sorted(c["cand"].items(), key=lambda kv: (-kv[1], kv[0]))[:sc["seats"]]:
                seats[p] += 1
            votes, method = dict(votes), "exacto por candidato"
        else:
            votes = dict(c["votes"])
            seats = dhondt.senate_party_level(votes, sc["seats"], sc["max_votes"])
            method = "aproximado por partido"
        for p, s in seats.items():
            totals[_national_key(p, c["family"].get(p))] += s
            if c["has_official"] and s != c["official"].get(p, 0):
                mismatches.append({"circ": sc["id"], "party_raw": p, "estimated": s, "official": c["official"].get(p, 0)})
        out.append({**sc, "available": True, "method": method, "parties": [
            {"party_raw": p, "party_family": c["family"].get(p), "votes": v, "seats": seats[p]}
            for p, v in sorted(votes.items(), key=lambda kv: -kv[1])]})
    return {
        "seats_total": sum(sc["seats"] for sc in senate_circunscripciones(eid)),
        "method": "por candidato si hay votos por candidato; si no, aproximacion por partido "
                  "(dhondt.senate_party_level). En modo candidato, votes = candidato mas votado del partido",
        "source": source, "circunscripciones": out, "seats": {p: s for p, s in totals.items() if s},
        "differences_vs_official": mismatches,
    }


def _senate_circs(results: Path, municipal: Path) -> tuple[dict, str]:
    """Provincias normales desde el fichero provincial; islas desde el municipal (si existe)."""
    insular = ("07", "35", "38")
    circs, used = {}, []
    if results.exists():
        rows = _pick_scope_by_election([r for r in _read_parquet(results) if r.get("chamber") == "senado"])
        circs.update(group_circunscripciones(rows, lambda r: None if r["prov_code"] in insular else r["prov_code"]))
        used.append("results_provincia.parquet")
    if municipal.exists():
        rows = [r for r in _read_parquet(municipal) if r.get("chamber") == "senado" and r.get("prov_code") in insular]
        if rows:
            rows = _pick_scope_by_election(rows)
            circs.update(group_circunscripciones(rows, lambda r: island_of(r["cumun"], r["election_id"])))
            used.append("results_municipio.parquet (islas, sin CERA asignable)")
    return circs, " + ".join(used) or "sin datos"


def _party_info(mapping: Path) -> dict:
    if not mapping.exists():
        return {}
    return {r["party_raw"]: {k: r.get(k) for k in ("party_family", "party_name", "color_hex")}
            for r in _read_parquet(mapping)}


def build(results: Path, municipal: Path, mapping: Path) -> dict:
    base = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "rules": {"threshold": 0.03, "threshold_base": "votos validos (candidaturas + blancos)",
                  "tie_rule": "mas votos totales; si empatan, sorteo (LOREG 163.1.d)",
                  "single_member": sorted(SINGLE_MEMBER), "majorities": MAJORITIES},
        "seats_by_election": SEATS_BY_ELECTION,
        "provinces": {p: {"name": n, "ccaa_code": c} for p, (n, c) in PROVINCES.items()},
        "parties": _party_info(mapping),
        "elections": {},
        "warnings": [],
    }
    if not results.exists():
        base["warnings"].append(f"no existe {results}; solo se publican tablas de escaños")
        return base
    rows = [r for r in _read_parquet(results) if r.get("chamber", "congreso") == "congreso"]
    senate, senate_src = _senate_circs(results, municipal)
    for eid in SEATS_BY_ELECTION:
        erows = [r for r in rows if r["election_id"] == eid]
        if not erows:
            base["warnings"].append(f"{eid}: sin filas de Congreso")
            continue
        erows, scope = _pick_scope(erows)
        circs = group_circunscripciones(erows, lambda r: r["prov_code"])
        e = build_congreso(eid, circs)
        e["vote_scope_used"] = scope
        e["data_status"] = sorted({s for c in e["circunscripciones"] for s in c["data_status"]})
        if eid == "2023_07_23_GEN":
            diff = {k: (e["national"]["seats"].get(k, 0), v) for k, v in OFFICIAL_NATIONAL_2023.items()
                    if e["national"]["seats"].get(k, 0) != v}
            e["validation"]["national_reference_jec_2023"] = {"matches": not diff, "differences": diff}
        e["senado"] = build_senado(eid, senate, senate_src)
        base["elections"][eid] = e
    return base


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--results", type=Path, default=ELECTORAL / "results_provincia.parquet")
    ap.add_argument("--municipal", type=Path, default=ELECTORAL / "results_municipio.parquet")
    ap.add_argument("--mapping", type=Path, default=ELECTORAL / "party_mapping.parquet")
    ap.add_argument("--output", type=Path, default=ROOT / "web" / "site_data" / "simulator_base.json")
    ap.add_argument("--fail-on-mismatch", action="store_true",
                    help="sale con codigo 1 si el reparto no reproduce los escaños oficiales")
    args = ap.parse_args(argv)

    data = build(args.results, args.municipal, args.mapping)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":"), default=float),
                           encoding="utf-8")
    failed = False
    for eid, e in data["elections"].items():
        v = e["validation"]
        print(f"{eid}: oficial={'si' if v['official_available'] else 'no'} "
              f"coincide={v['matches_official']} discrepancias={len(v['mismatches'])} "
              f"gallagher={e['national']['gallagher']}")
        failed |= v["official_available"] and not v["matches_official"]
    for w in data["warnings"]:
        print("AVISO:", w)
    print(f"escrito {args.output} ({args.output.stat().st_size / 1024:.0f} KB)")
    return 1 if failed and args.fail_on_mismatch else 0


if __name__ == "__main__":
    sys.exit(main())
