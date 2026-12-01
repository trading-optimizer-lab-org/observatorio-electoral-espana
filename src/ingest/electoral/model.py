"""Contenedores intermedios, en columnas, comunes a todas las fuentes."""

from __future__ import annotations

from dataclasses import dataclass, field

UNIT_FIELDS = ["unit_id", "prov_code", "cumun", "dist_code", "cusec", "mesa_code",
               "censo", "votantes", "validos", "blancos", "nulos"]
VOTE_FIELDS = ["unit_id", "party_code", "party_raw", "party_name",
               "candidate_id", "candidate_name", "votos"]
PROV_FIELDS = ["prov_code", "party_raw", "party_name", "candidate_id", "candidate_name",
               "votos", "escanos", "censo", "votantes", "validos", "blancos", "nulos"]


def _cols(names):
    return {n: [] for n in names}


@dataclass
class UnitBatch:
    """Resultados residentes por unidad (mesa o municipio) de una eleccion y camara."""

    election_id: str
    chamber: str
    data_status: str
    source: str
    level: str  # "mesa" | "municipio"
    units: dict = field(default_factory=lambda: _cols(UNIT_FIELDS))
    votes: dict = field(default_factory=lambda: _cols(VOTE_FIELDS))
    mun_names: dict = field(default_factory=dict)
    # votos CERA por (prov_code, party_raw, candidate_id) cuando la fuente los trae aparte
    cera_votes: dict = field(default_factory=dict)
    parties: list = field(default_factory=list)  # entradas para party_mapping

    def add_unit(self, **kw) -> None:
        for k in UNIT_FIELDS:
            self.units[k].append(kw.get(k))

    def add_vote(self, **kw) -> None:
        for k in VOTE_FIELDS:
            self.votes[k].append(kw.get(k))

    @property
    def n_units(self) -> int:
        return len(self.units["unit_id"])


@dataclass
class ProvinceBatch:
    """Resultados por circunscripcion provincial (con escanos oficiales)."""

    election_id: str
    chamber: str
    data_status: str
    source: str
    vote_scope: str  # "total" (incluye CERA) | "resident"
    rows: list = field(default_factory=list)
    parties: list = field(default_factory=list)
