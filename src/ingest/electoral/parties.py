"""Armonizacion de candidaturas (party_raw -> party_family) y colores oficiales.

Reglas explicitas y ordenadas sobre la sigla oficial (y la denominacion cuando hace falta).
No se fusionan marcas distintas por inferencia: p. ej. FRENTE AMPLIO (2026) no se agrupa con
SUMAR (2023) porque la propia difusion oficial del 29N lo marca "sin candidatura en 2023".
"""

from __future__ import annotations

import re
import unicodedata

# Colores tomados del catalogo oficial de la difusion del 29N (getPartidosColorAgrup), por familia.
FAMILY_COLORS = {
    "PP": "#0556A1", "PSOE": "#E11318", "VOX": "#1EC118", "SUMAR": "#FF0B57",
    "FRENTE_AMPLIO": "#B8D856", "PODEMOS": "#8A64E9", "ERC": "#FF4D5A", "JUNTS": "#00C5B3",
    "EH_BILDU": "#8CB500", "PNV": "#288A59", "BNG": "#76B2E1", "CC": "#E8C900",
    "UPN": "#0556A1", "SALF": "#9D4F2A", "ADELANTE_ANDALUCIA": "#24C87F", "COMPROMIS": "#F15722",
    "NC": "#7FBF3F", "UPC_CANARIAS": "#B8D856", "EXISTE": "#01653F", "GBAI": "#FA8278",
    "CUP": "#FFED00", "PACMA": "#8DA000", "CS": "#EB6109", "OTROS": "#9E9E9E",
}

# (patron sobre sigla normalizada, familia). Se evalua en orden; gana la primera coincidencia.
_SIGLA_RULES = [
    (r"^NC-BC, PODEMOS, IU, SUMAR$", "UPC_CANARIAS"),
    (r"^ERC\b", "ERC"),  # antes que BILDU: Senado 2026 'ERC-EH BILDU' es ERC
    (r"BILDU", "EH_BILDU"),  # 'EH BILDU-ERC' (Senado 2026, Euskadi y Navarra) es EH Bildu
    (r"PNV", "PNV"),
    (r"^B\.?N\.?G\.?$|^BNG\b", "BNG"),
    (r"JXCAT|JUNTS", "JUNTS"),
    (r"^U\.?P\.?N", "UPN"),
    (r"^CCA\b|^CCA-|CCA$|^1\.?.?CAN", "CC"),
    (r"^NC-BC$|^NC$", "NC"),
    (r"^SALF$", "SALF"),
    (r"PSOE|^PSC\b|^PSC-", "PSOE"),
    (r"^PP$|^PP-|-PP$", "PP"),
    (r"^VOX$", "VOX"),
    (r"^FA$|FRENTE AMPLI|FRONT AMPLI|FRONTE AMPLA|FRONTE ZABALA|FRENTE AMPLIU", "FRENTE_AMPLIO"),
    (r"^PODEMOS$|^PODEMOS-", "PODEMOS"),
    (r"SUMAR", "SUMAR"),
    (r"COMPROMIS", "COMPROMIS"),
    (r"^ADELANTE ANDALUCIA$", "ADELANTE_ANDALUCIA"),
    (r"EXISTE", "EXISTE"),
    (r"^GBAI$", "GBAI"),
    (r"^CUP\b", "CUP"),
    (r"^PACMA$", "PACMA"),
    (r"^CS$|^C'S$|CIUDADANOS", "CS"),
]
# Reglas sobre la denominacion completa, para siglas ambiguas.
_NAME_RULES = [
    (r"SE ACABO LA FIESTA", "SALF"),
    (r"PARTIDO POPULAR|PARTIT POPULAR", "PP"),
    (r"FRENTE AMPLI|FRONT AMPLI", "FRENTE_AMPLIO"),
    (r"^PODEMOS$", "PODEMOS"),
    (r"COALICION CANARIA", "CC"),
    (r"\bSUMAR\b", "SUMAR"),  # Senado 2023: 'ECP' = 'SUMAR - EN COMU PODEM - SUMAR'
]


def normalize_text(value: str | None) -> str:
    if not value:
        return ""
    s = unicodedata.normalize("NFKD", str(value))
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", s).strip().upper()


def party_family(party_raw: str | None, party_name: str | None = None) -> str:
    sig = normalize_text(party_raw)
    for pattern, fam in _SIGLA_RULES:
        if sig and re.search(pattern, sig):
            return fam
    name = normalize_text(party_name)
    for pattern, fam in _NAME_RULES:
        if name and re.search(pattern, name):
            return fam
    return "OTROS"


def party_color(family: str, official: str | None = None) -> str:
    if official and re.fullmatch(r"#[0-9A-Fa-f]{6}", official.strip()):
        return official.strip().upper()
    return FAMILY_COLORS.get(family, FAMILY_COLORS["OTROS"])


def build_mapping(entries: list[dict]) -> list[dict]:
    """entries: dicts con party_raw, party_name, color y group_sigla/group_name (opcionales:
    candidatura cabecera de la agrupacion oficial). Devuelve una fila por party_raw.
    Resultado independiente del orden: nombre = primero sin caracteres perdidos; familia = la
    de la sigla, o si es OTROS la de alguna agrupacion oficial conocida; color = oficial."""
    bad = chr(0xFFFD)
    groups: dict[str, list[dict]] = {}
    for e in entries:
        raw = (e.get("party_raw") or "").strip()
        if raw:
            groups.setdefault(raw, []).append(e)
    out = []
    for raw, es in groups.items():
        names = [(e.get("party_name") or "").strip() for e in es if e.get("party_name")]
        name = next((n for n in names if bad not in n), names[0] if names else raw)
        fam = party_family(raw, name)
        if fam == "OTROS":
            fams = sorted({party_family(e["group_sigla"], e.get("group_name"))
                           for e in es if e.get("group_sigla")} - {"OTROS"})
            fam = fams[0] if len(fams) == 1 else fam
        color = next((e["color"] for e in es if e.get("color")), None)
        out.append({"party_raw": raw, "party_family": fam, "party_name": name,
                    "color_hex": party_color(fam, color)})
    return sorted(out, key=lambda r: (r["party_family"], r["party_raw"]))
