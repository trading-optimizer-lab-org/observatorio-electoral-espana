"""Motor electoral exacto segun la LOREG (arts. 162, 163, 165 y 166).

Toda la aritmetica de cocientes y barreras usa fracciones exactas, sin floats.
Empates de cociente: gana la candidatura con mas votos totales (art. 163.1.d).
Si tambien empatan en votos, la ley manda sorteo: aqui se resuelve por orden
alfabetico y se marca `tie_by_lot=True` para que la web lo avise.
"""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from itertools import combinations
from math import ceil, floor, sqrt
from typing import Callable, Mapping

from simulator.tables import MAJORITIES, SINGLE_MEMBER

DIVISORS: dict[str, Callable[[int], int]] = {
    "dhondt": lambda k: k,
    "sainte_lague": lambda k: 2 * k - 1,
}


def _frac(x: float | int | str | Fraction) -> Fraction:
    return Fraction(str(x)) if isinstance(x, float) else Fraction(x)


@dataclass(frozen=True)
class Allocation:
    seats: dict[str, int]
    winners: list[tuple[str, Fraction]]  # (partido, cociente) en orden de asignacion
    first_loser: tuple[str, Fraction] | None
    eligible: frozenset[str]
    valid: int
    threshold_votes: Fraction
    tie_by_lot: bool


def allocate(
    votes: Mapping[str, int],
    seats: int,
    blank: int = 0,
    threshold: float | Fraction = 0.03,
    method: str = "dhondt",
) -> Allocation:
    """Reparto por cocientes con barrera sobre votos validos (candidaturas + blancos)."""
    if seats < 0 or blank < 0 or any(v < 0 for v in votes.values()):
        raise ValueError("escaños, blancos y votos deben ser no negativos")
    div = DIVISORS[method]
    valid = sum(votes.values()) + blank
    t_votes = _frac(threshold) * valid
    eligible = frozenset(p for p, v in votes.items() if v > 0 and v >= t_votes)
    cands = sorted(
        ((Fraction(votes[p], div(k)), votes[p], p) for p in eligible for k in range(1, seats + 1)),
        key=lambda c: (-c[0], -c[1], c[2]),
    )
    won = cands[:seats]
    loser = cands[seats] if len(cands) > seats else None
    result = {p: 0 for p in votes}
    for _, _, p in won:
        result[p] += 1
    tie = bool(won and loser and won[-1][0] == loser[0] and won[-1][1] == loser[1] and won[-1][2] != loser[2])
    return Allocation(
        seats=result,
        winners=[(p, q) for q, _, p in won],
        first_loser=(loser[2], loser[0]) if loser else None,
        eligible=eligible,
        valid=valid,
        threshold_votes=t_votes,
        tie_by_lot=tie,
    )


def allocate_province(
    prov_code: str,
    votes: Mapping[str, int],
    seats: int,
    blank: int = 0,
    threshold: float | Fraction = 0.03,
    method: str = "dhondt",
) -> Allocation:
    """Como `allocate`, pero en Ceuta y Melilla gana el mas votado sin barrera (art. 163.2)."""
    if prov_code in SINGLE_MEMBER:
        threshold = 0
    return allocate(votes, seats, blank, threshold, method)


def _min_votes_guess(votes: Mapping[str, int], seats: int, blank: int, party: str,
                     threshold: Fraction, method: str, base: Allocation) -> int:
    """Estimacion analitica de los votos extra para ganar un escaño mas (luego se verifica)."""
    div = DIVISORS[method]
    v = votes[party]
    target = base.seats[party] + 1
    others = sorted(
        ((Fraction(votes[o], div(k)), votes[o]) for o in base.eligible if o != party for k in range(1, seats + 1)),
        key=lambda c: (-c[0], -c[1]),
    )
    need = 0
    idx = seats - target  # cociente rival que hay que superar
    if 0 <= idx < len(others):
        rq, rv = others[idx]
        d = div(target)
        n0 = floor(rq * d)
        need = n0 if (Fraction(n0, d) == rq and n0 > rv) else n0 + 1
    if threshold < 1:
        need = max(need, ceil(threshold * (base.valid - v) / (1 - threshold)))
    return max(need - v, 1)


def votes_to_gain_seat(
    votes: Mapping[str, int],
    seats: int,
    party: str,
    blank: int = 0,
    threshold: float | Fraction = 0.03,
    method: str = "dhondt",
) -> dict | None:
    """Votos adicionales minimos para que `party` gane un escaño mas, y quien lo pierde.

    Recalcula el reparto completo, asi que incluye el efecto de la barrera
    (sumar votos sube el 3 % que deben superar los demas).
    """
    t = _frac(threshold)
    base = allocate(votes, seats, blank, t, method)
    target = base.seats[party] + 1
    if target > seats:
        return None

    def run(x: int) -> Allocation:
        return allocate({**votes, party: votes[party] + x}, seats, blank, t, method)

    hi = _min_votes_guess(votes, seats, blank, party, t, method, base)
    while run(hi).seats[party] < target:
        hi *= 2
    if hi > 1 and run(hi - 1).seats[party] >= target:
        lo = 0  # run(0) no alcanza; busqueda binaria del minimo
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if run(mid).seats[party] >= target:
                hi = mid
            else:
                lo = mid
    after = run(hi).seats
    losers = [p for p in after if after[p] < base.seats.get(p, 0)]
    return {"party": party, "current_seats": base.seats[party], "votes_needed": hi, "takes_from": losers}


def votes_to_lose_seat(
    votes: Mapping[str, int],
    seats: int,
    party: str,
    blank: int = 0,
    threshold: float | Fraction = 0.03,
    method: str = "dhondt",
) -> int | None:
    """Votos minimos que `party` tendria que perder para quedarse con un escaño menos."""
    t = _frac(threshold)
    current = allocate(votes, seats, blank, t, method).seats[party]
    if current == 0:
        return None

    def loses(y: int) -> bool:
        return allocate({**votes, party: votes[party] - y}, seats, blank, t, method).seats[party] < current

    lo, hi = 0, votes[party]
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if loses(mid):
            hi = mid
        else:
            lo = mid
    return hi


def seat_analysis(
    votes: Mapping[str, int],
    seats: int,
    blank: int = 0,
    threshold: float | Fraction = 0.03,
    method: str = "dhondt",
    prov_code: str | None = None,
) -> dict:
    """Reparto, ultimo escaño, escaños marginales y votos sin representacion de una circunscripcion."""
    if prov_code in SINGLE_MEMBER:
        threshold = 0
    alloc = allocate(votes, seats, blank, threshold, method)
    marginal = [
        m for p in sorted(votes) if votes[p] > 0
        if (m := votes_to_gain_seat(votes, seats, p, blank, threshold, method)) is not None
    ]
    marginal.sort(key=lambda m: m["votes_needed"])
    last = alloc.winners[-1] if alloc.winners else None
    return {
        "seats": alloc.seats,
        "valid": alloc.valid,
        "threshold_votes": float(alloc.threshold_votes),
        "eligible": sorted(alloc.eligible),
        "tie_by_lot": alloc.tie_by_lot,
        "last_seat": {"party": last[0], "quotient": float(last[1]), "seat_number": seats} if last else None,
        "next_quotient": {"party": alloc.first_loser[0], "quotient": float(alloc.first_loser[1])}
        if alloc.first_loser else None,
        "last_seat_margin": votes_to_lose_seat(votes, seats, last[0], blank, threshold, method) if last else None,
        "marginal": marginal,
        "wasted_votes": {p: v for p, v in votes.items() if v > 0 and alloc.seats[p] == 0},
    }


def gallagher(votes: Mapping[str, int], seats: Mapping[str, int]) -> float:
    """Indice de minimos cuadrados de Gallagher (LSq) en puntos porcentuales.

    Cuotas de voto sobre votos a candidaturas (sin blancos).
    """
    total_v = sum(votes.values())
    total_s = sum(seats.values())
    if total_v == 0 or total_s == 0:
        return 0.0
    keys = set(votes) | set(seats)
    sq = sum((100 * votes.get(k, 0) / total_v - 100 * seats.get(k, 0) / total_s) ** 2 for k in keys)
    return sqrt(sq / 2)


def votes_per_seat(votes: Mapping[str, int], seats: Mapping[str, int]) -> dict[str, float | None]:
    return {p: (votes[p] / seats[p] if seats.get(p) else None) for p in votes}


def majorities(seats: Mapping[str, int]) -> dict:
    """Mayorias del Congreso y que partidos las alcanzan en solitario."""
    return {
        name: {"seats_needed": q, "single_party": [p for p, s in seats.items() if s >= q]}
        for name, q in MAJORITIES.items()
    }


def minimal_winning_coalitions(seats: Mapping[str, int], quota: int = 176, max_size: int = 6) -> list[dict]:
    """Coaliciones que suman `quota` y en las que sobra cualquier socio que se quite.

    Solo devuelve coaliciones minimas: si quitas un partido, dejan de llegar.
    """
    parties = sorted((p for p, s in seats.items() if s > 0), key=lambda p: -seats[p])
    out = []
    for size in range(1, min(max_size, len(parties)) + 1):
        for combo in combinations(parties, size):
            total = sum(seats[p] for p in combo)
            if total >= quota and all(total - seats[p] < quota for p in combo):
                out.append({"parties": list(combo), "seats": total})
    out.sort(key=lambda c: (len(c["parties"]), -c["seats"]))
    return out


def senate_party_level(votes: Mapping[str, int], seats: int, max_votes: int) -> dict[str, int]:
    """Senado (voto limitado, art. 166) con datos agregados por partido.

    Supone que cada partido presenta min(max_votes, seats) candidatos y que todos
    reciben los votos del partido. Con votos por candidato reales el resultado
    puede variar si hay mucho voto cruzado.
    """
    cands = sorted(
        ((v, p) for p, v in votes.items() if v > 0 for _ in range(min(max_votes, seats))),
        key=lambda c: (-c[0], c[1]),
    )
    out = {p: 0 for p in votes}
    for _, p in cands[:seats]:
        out[p] += 1
    return out
