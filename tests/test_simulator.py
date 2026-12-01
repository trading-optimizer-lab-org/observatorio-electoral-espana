"""Tests del motor electoral con casos oficiales de 2023.

Madrid, Barcelona y Soria: cifras del escrutinio general (JEC, BOE-A-2023-18907,
cuadros II y III, con voto CERA). Ceuta: escrutinio provisional de la noche
electoral (Ministerio del Interior), suficiente para el reparto de 1 escaño.
"""

import json
from fractions import Fraction

import pytest

from simulator import dhondt, tables
from simulator.dhondt import (
    allocate,
    allocate_province,
    gallagher,
    minimal_winning_coalitions,
    seat_analysis,
    senate_party_level,
    votes_to_gain_seat,
    votes_to_lose_seat,
)

MADRID_2023 = {
    "PP": 1463183, "PSOE": 1004599, "SUMAR": 557780, "VOX": 506164, "PACMA": 21742,
    "FO": 7652, "PUM+J": 6749, "RECORTES CERO": 3784, "PCTE": 3407, "PH": 2902, "FE de las JONS": 1751,
}
MADRID_2023_BLANK = 28960

BARCELONA_2023 = {
    "PSC": 952347, "SUMAR": 405993, "PP": 367519, "ERC": 328697, "JUNTS": 258159, "VOX": 201775,
    "CUP-PR": 67266, "PACMA": 28201, "PDeCAT-E-CiU": 24452, "FO": 6048, "RECORTES CERO": 3104, "PCTE": 2858,
}
BARCELONA_2023_BLANK = 21059

SORIA_2023 = {
    "PP": 18895, "PSOE": 14966, "SY": 9697, "VOX": 4978, "SUMAR": 1711, "PACMA": 94,
    "FO": 68, "PCTE": 43, "PUM+J": 23, "RECORTES CERO": 9,
}
SORIA_2023_BLANK = 285

CEUTA_2023 = {"PP": 12885, "PSOE": 11299, "VOX": 7742, "SUMAR": 812, "LB": 52, "FO": 52,
              "RECORTES CERO": 33, "PUM+J": 29}
CEUTA_2023_BLANK = 332


def nonzero(seats):
    return {p: s for p, s in seats.items() if s}


# --- Tablas oficiales ---------------------------------------------------

def test_seat_tables_sum_350_and_52_circunscripciones():
    for seats in tables.SEATS_BY_ELECTION.values():
        assert sum(seats.values()) == 350
        assert len(seats) == 52
        assert set(seats) == set(tables.PROVINCES)


def test_2026_changes_vs_2023_are_only_madrid_and_cadiz():
    diff = {p: (tables.SEATS_2023[p], tables.SEATS_2026[p])
            for p in tables.PROVINCES if tables.SEATS_2023[p] != tables.SEATS_2026[p]}
    assert diff == {"11": (9, 8), "28": (37, 38)}


def test_known_2023_sizes():
    s = tables.SEATS_2023
    assert (s["28"], s["08"], s["42"], s["51"], s["52"], s["46"]) == (37, 32, 2, 1, 1, 16)


def test_senate_totals():
    c23 = tables.senate_circunscripciones(tables.ELECTION_2023)
    c26 = tables.senate_circunscripciones(tables.ELECTION_2026)
    assert sum(c["seats"] for c in c23) == 208
    assert sum(c["seats"] for c in c26) == 209
    by_id = {c["id"]: c for c in c26}
    assert by_id["ibiza"]["seats"] == by_id["formentera"]["seats"] == 1
    assert (by_id["mallorca"]["seats"], by_id["mallorca"]["max_votes"]) == (3, 2)
    assert (by_id["51"]["seats"], by_id["51"]["max_votes"]) == (2, 2)
    assert (by_id["28"]["seats"], by_id["28"]["max_votes"]) == (4, 3)


def test_island_mapping():
    assert tables.island_of("07040", tables.ELECTION_2026) == "mallorca"
    assert tables.island_of("07024", tables.ELECTION_2026) == "formentera"
    assert tables.island_of("07024", tables.ELECTION_2023) == "ibiza_formentera"
    assert tables.island_of("38901", tables.ELECTION_2026) == "el_hierro"
    assert tables.island_of("35016", tables.ELECTION_2026) == "gran_canaria"
    assert tables.island_of("28079", tables.ELECTION_2026) is None


# --- D'Hondt con casos oficiales ----------------------------------------

def test_madrid_2023_official():
    a = allocate(MADRID_2023, 37, MADRID_2023_BLANK)
    assert a.valid == 3608673
    assert nonzero(a.seats) == {"PP": 16, "PSOE": 10, "SUMAR": 6, "VOX": 5}


def test_barcelona_2023_official_and_threshold_excludes_cup():
    a = allocate(BARCELONA_2023, 32, BARCELONA_2023_BLANK)
    assert a.valid == 2667478
    assert nonzero(a.seats) == {"PSC": 13, "SUMAR": 5, "PP": 5, "ERC": 4, "JUNTS": 3, "VOX": 2}
    assert "CUP-PR" not in a.eligible
    assert a.threshold_votes == Fraction(3, 100) * 2667478


def test_soria_2023_official():
    a = allocate(SORIA_2023, 2, SORIA_2023_BLANK)
    assert nonzero(a.seats) == {"PP": 1, "PSOE": 1}


def test_ceuta_2023_single_member():
    a = allocate_province("51", CEUTA_2023, 1, CEUTA_2023_BLANK)
    assert nonzero(a.seats) == {"PP": 1}


def test_threshold_matters_and_zero_threshold():
    # C tiene 2,9 %: sin barrera gana el escaño 33 (290 > 6000/21 y > 3710/13).
    votes = {"A": 6000, "B": 3710, "C": 290}
    assert allocate(votes, 33, 0, 0.03).seats["C"] == 0
    assert allocate(votes, 33, 0, 0).seats["C"] == 1


def test_blank_votes_count_in_threshold_denominator():
    # D tiene 3,03 % de los votos a candidaturas, pero solo 2,94 % de los validos con blancos.
    votes = {"A": 5000, "B": 3000, "C": 1600, "D": 300}
    assert "D" in allocate(votes, 10, blank=0).eligible
    assert "D" not in allocate(votes, 10, blank=300).eligible


def test_threshold_is_inclusive_exactly_3_percent():
    votes = {"A": 970, "B": 30}
    assert "B" in allocate(votes, 5).eligible


def test_quotient_tie_goes_to_party_with_more_votes():
    # A: 600/2 = 300 empata con B: 300/1; gana A por mas votos totales.
    a = allocate({"A": 600, "B": 300}, 2, threshold=0)
    assert a.seats == {"A": 2, "B": 0}
    assert not a.tie_by_lot


def test_full_tie_is_flagged_as_lot():
    a = allocate({"A": 100, "B": 100}, 1, threshold=0)
    assert a.tie_by_lot
    assert sum(a.seats.values()) == 1


# --- Escaños marginales ---------------------------------------------------

def test_madrid_2023_marginal_psoe_needs_1340():
    m = votes_to_gain_seat(MADRID_2023, 37, "PSOE", MADRID_2023_BLANK)
    assert m["votes_needed"] == 1340
    assert m["takes_from"] == ["PP"]
    a = allocate({**MADRID_2023, "PSOE": MADRID_2023["PSOE"] + 1339}, 37, MADRID_2023_BLANK)
    assert a.seats["PSOE"] == 10


def test_soria_2023_marginal_soria_ya_needs_5270():
    m = votes_to_gain_seat(SORIA_2023, 2, "SY", SORIA_2023_BLANK)
    assert m["votes_needed"] == 5270
    assert m["takes_from"] == ["PSOE"]


def test_seat_analysis_madrid():
    r = seat_analysis(MADRID_2023, 37, MADRID_2023_BLANK)
    assert r["last_seat"]["party"] == "PP"
    assert int(r["last_seat"]["quotient"]) == 91448
    assert r["next_quotient"]["party"] == "PSOE"
    assert r["marginal"][0]["party"] == "PSOE"
    assert r["marginal"][0]["votes_needed"] == 1340
    assert r["wasted_votes"]["PACMA"] == 21742
    assert "PP" not in r["wasted_votes"]
    # El PP pierde su 16.º escaño si su cociente baja del 11.º del PSOE (1004599/11*16).
    assert r["last_seat_margin"] == votes_to_lose_seat(MADRID_2023, 37, "PP", MADRID_2023_BLANK)
    assert r["last_seat_margin"] == 1463183 - 1461234


def test_marginal_sub_threshold_party_must_reach_barrier():
    votes = {"A": 5000, "B": 4000, "C": 100}
    m = votes_to_gain_seat(votes, 3, "C", threshold=0.03)
    after = allocate({**votes, "C": 100 + m["votes_needed"]}, 3)
    before = allocate({**votes, "C": 99 + m["votes_needed"]}, 3)
    assert after.seats["C"] == 1 and before.seats["C"] == 0


# --- Proporcionalidad y sistemas alternativos ---------------------------

def test_gallagher_known_values():
    assert gallagher({"A": 50, "B": 50}, {"A": 1, "B": 1}) == 0
    # cuotas 60/40, escaños 100/0: sqrt(0.5*(40^2+40^2)) = 40
    assert gallagher({"A": 60, "B": 40}, {"A": 1, "B": 0}) == pytest.approx(40.0)
    assert gallagher({"A": 60, "B": 30, "C": 10}, {"A": 7, "B": 3, "C": 0}) == pytest.approx(
        (0.5 * (10 ** 2 + 0 ** 2 + 10 ** 2)) ** 0.5)


def test_sainte_lague_vs_dhondt():
    votes = {"A": 53000, "B": 24000, "C": 23000}
    assert nonzero(allocate(votes, 7, threshold=0).seats) == {"A": 4, "B": 2, "C": 1}
    assert nonzero(allocate(votes, 7, threshold=0, method="sainte_lague").seats) == {"A": 3, "B": 2, "C": 2}


def test_single_national_constituency_2023():
    # Votos estatales oficiales 2023 de las candidaturas con escaño (BOE-A-2023-18907 / Interior).
    national = {"PP": 8160837, "PSOE": 7821718, "VOX": 3057000, "SUMAR": 3044996, "ERC": 466020,
                "JUNTS": 395429, "EH_BILDU": 335129, "PNV": 277289, "BNG": 153995, "CC": 116363, "UPN": 52188}
    a3 = allocate(national, 350, threshold=0.03)
    assert sum(a3.seats.values()) == 350
    assert set(nonzero(a3.seats)) == {"PP", "PSOE", "VOX", "SUMAR"}
    a0 = allocate(national, 350, threshold=0)
    assert a0.seats["ERC"] > 0 and sum(a0.seats.values()) == 350
    a5 = allocate(national, 350, threshold=0.05)
    assert set(nonzero(a5.seats)) == {"PP", "PSOE", "VOX", "SUMAR"}


def test_majorities_and_coalitions():
    seats_2023 = {"PP": 137, "PSOE": 121, "VOX": 33, "SUMAR": 31, "ERC": 7, "JUNTS": 7,
                  "EH_BILDU": 6, "PNV": 5, "BNG": 1, "CC": 1, "UPN": 1}
    assert sum(seats_2023.values()) == 350
    maj = dhondt.majorities(seats_2023)
    assert maj["absoluta"]["seats_needed"] == 176
    assert maj["tres_quintos"]["seats_needed"] == 210
    assert maj["dos_tercios"]["seats_needed"] == 234
    coal = minimal_winning_coalitions(seats_2023, 176)
    assert {"parties": ["PP", "PSOE"], "seats": 258} in coal
    for c in coal:
        assert c["seats"] >= 176
        assert all(c["seats"] - seats_2023[p] < 176 for p in c["parties"])


# --- Senado -------------------------------------------------------------

def test_senate_limited_vote():
    assert nonzero(senate_party_level({"A": 100, "B": 90, "C": 10}, 4, 3)) == {"A": 3, "B": 1}
    assert nonzero(senate_party_level({"A": 100, "B": 90}, 3, 2)) == {"A": 2, "B": 1}
    assert nonzero(senate_party_level({"A": 100, "B": 90}, 2, 2)) == {"A": 2}
    assert nonzero(senate_party_level({"A": 100, "B": 90}, 1, 1)) == {"A": 1}


# --- run.py con datos sinteticos ----------------------------------------

def test_run_builds_simulator_base(tmp_path):
    pa = pytest.importorskip("pyarrow")
    pq = pytest.importorskip("pyarrow.parquet")
    from simulator import run

    rows = []
    for eid, seats in tables.SEATS_BY_ELECTION.items():
        for prov, n in seats.items():
            votes = {"PP": 1000 * n + 7, "PSOE": 800 * n + 3, "OTRO": 10}
            official = allocate_province(prov, votes, n, 50).seats
            for party, v in votes.items():
                rows.append({
                    "election_id": eid, "chamber": "congreso", "data_status": "definitive",
                    "vote_scope": "total", "ccaa_code": tables.PROVINCES[prov][1], "prov_code": prov,
                    "prov_name": tables.PROVINCES[prov][0], "censo": 10000 * n, "votantes": 2000 * n,
                    "validos": sum(votes.values()) + 50, "blancos": 50, "nulos": 5,
                    "party_raw": party, "party_family": party if party != "OTRO" else "OTROS",
                    "votos": v, "escanos_oficiales": official[party],
                })
    src = tmp_path / "results_provincia.parquet"
    pq.write_table(pa.Table.from_pylist(rows), src)
    out = tmp_path / "simulator_base.json"
    rc = run.main(["--results", str(src), "--output", str(out), "--fail-on-mismatch"])
    assert rc == 0
    data = json.loads(out.read_text(encoding="utf-8"))
    for eid in tables.SEATS_BY_ELECTION:
        e = data["elections"][eid]
        assert e["validation"]["matches_official"] is True
        assert sum(c["seats"] for c in e["circunscripciones"]) == 350
        assert sum(e["national"]["seats"].values()) == 350
        assert "sainte_lague" in e["alternatives"]
        assert "single_constituency_3" in e["alternatives"]


def test_run_senate_exact_by_candidate_and_islands(tmp_path):
    pa = pytest.importorskip("pyarrow")
    pq = pytest.importorskip("pyarrow.parquet")
    from simulator import run

    eid = tables.ELECTION_2026
    base = {"election_id": eid, "chamber": "senado", "data_status": "provisional", "vote_scope": "total",
            "censo": 100, "votantes": 90, "validos": 80, "blancos": 0, "nulos": 0}
    prov_rows = []
    # Soria: un candidato del PSOE adelanta a un candidato del PP (voto cruzado).
    for cid, party, v, won in [("1", "PP", 100, 1), ("2", "PP", 95, 1), ("3", "PP", 80, 0),
                               ("4", "PSOE", 90, 1), ("5", "PSOE", 85, 1), ("6", "PSOE", 70, 0)]:
        prov_rows.append({**base, "prov_code": "42", "party_raw": party, "party_family": party,
                          "candidate_id": cid, "votos": v, "escanos_oficiales": won})
    congreso = {**base, "chamber": "congreso", "prov_code": "42", "party_raw": "PP", "party_family": "PP",
                "candidate_id": None, "votos": 10, "escanos_oficiales": 2}
    src = tmp_path / "prov.parquet"
    pq.write_table(pa.Table.from_pylist(prov_rows + [congreso]), src)
    mun_rows = [{**base, "prov_code": "07", "cumun": cumun, "party_raw": party, "party_family": party,
                 "candidate_id": cid, "votos": v}
                for cumun, cid, party, v in [("07024", "f1", "PP", 50), ("07024", "f2", "PSOE", 60),
                                             ("07040", "m1", "PP", 500), ("07040", "m2", "PP", 490),
                                             ("07040", "m3", "PSOE", 495)]]
    mun = tmp_path / "mun.parquet"
    pq.write_table(pa.Table.from_pylist(mun_rows), mun)
    out = tmp_path / "sb.json"
    assert run.main(["--results", str(src), "--municipal", str(mun), "--output", str(out)]) == 0
    sen = json.loads(out.read_text(encoding="utf-8"))["elections"][eid]["senado"]
    assert sen["seats_total"] == 209
    by_id = {c["id"]: c for c in sen["circunscripciones"]}
    soria = {p["party_raw"]: p["seats"] for p in by_id["42"]["parties"]}
    assert soria == {"PP": 2, "PSOE": 2}  # el 2.º del PSOE (85) supera al 3.º del PP (80)
    assert sen["differences_vs_official"] == []
    assert by_id["28"]["available"] is False
    form = {p["party_raw"]: p["seats"] for p in by_id["formentera"]["parties"]}
    assert form == {"PSOE": 1, "PP": 0}
    mall = {p["party_raw"]: p["seats"] for p in by_id["mallorca"]["parties"]}
    assert mall == {"PP": 2, "PSOE": 1}
    assert by_id["mallorca"]["method"] == "exacto por candidato"


def test_senate_keeps_2026_resident_rows_when_2023_is_total(tmp_path):
    """Cada eleccion elige su vote_scope: el 'total' de 2023 no puede borrar el 'resident' de 2026."""
    pa = pytest.importorskip("pyarrow")
    pq = pytest.importorskip("pyarrow.parquet")
    from simulator import run

    rows, mun_rows = [], []
    for eid, scope in [(tables.ELECTION_2023, "total"), (tables.ELECTION_2026, "resident")]:
        base = {"election_id": eid, "data_status": "definitive", "vote_scope": scope,
                "censo": 1000, "votantes": 900, "validos": 800, "blancos": 0, "nulos": 0}
        rows.append({**base, "chamber": "congreso", "prov_code": "42", "party_raw": "PP",
                     "party_family": "PP", "candidate_id": None, "votos": 500, "escanos_oficiales": 2})
        for prov in ("28", "42", "51"):
            for cid, party, v in [("1", "PP", 300), ("2", "PP", 290), ("3", "PSOE", 280), ("4", "PSOE", 270)]:
                rows.append({**base, "chamber": "senado", "prov_code": prov, "party_raw": party,
                             "party_family": party, "candidate_id": f"{prov}-{cid}", "votos": v})
        mun_rows += [{**base, "chamber": "senado", "prov_code": "07", "cumun": "07040", "party_raw": "PP",
                      "party_family": "PP", "candidate_id": f"m{i}", "votos": 100 - i} for i in range(3)]
    src, mun = tmp_path / "prov.parquet", tmp_path / "mun.parquet"
    pq.write_table(pa.Table.from_pylist(rows), src)
    pq.write_table(pa.Table.from_pylist(mun_rows), mun)

    circs, _ = run._senate_circs(src, mun)
    for eid in (tables.ELECTION_2023, tables.ELECTION_2026):
        assert {(eid, c) for c in ("28", "42", "51", "mallorca")} <= set(circs)

    out = tmp_path / "sb.json"
    assert run.main(["--results", str(src), "--municipal", str(mun), "--output", str(out)]) == 0
    data = json.loads(out.read_text(encoding="utf-8"))["elections"]
    for eid, expected_total in [(tables.ELECTION_2023, 208), (tables.ELECTION_2026, 209)]:
        sen = data[eid]["senado"]
        assert sen["seats_total"] == expected_total
        by_id = {c["id"]: c for c in sen["circunscripciones"]}
        for cid, seats in [("28", 4), ("42", 4), ("51", 2), ("mallorca", 3)]:
            assert by_id[cid]["available"] is True
            assert sum(p["seats"] for p in by_id[cid]["parties"]) == seats
