"""Tablas oficiales de circunscripciones para Congreso y Senado.

Fuentes verificadas el 2026-12-01:
- 2023: Real Decreto 400/2023 (anexo) y resultados JEC BOE-A-2023-18907.
- 2026: Real Decreto 806/2026, de 5 de octubre (BOE-A-2026-20742, anexo).
  Unicos cambios frente a 2023: Madrid 37 -> 38 y Cadiz 9 -> 8.
- Senado: LOREG arts. 161, 165 y 166 (texto consolidado BOE 02/07/2026).
  En 2026 Ibiza y Formentera eligen un senador cada una (209 electos);
  en 2023 formaban la circunscripcion Ibiza-Formentera (208 electos).
"""

ELECTION_2023 = "2023_07_23_GEN"
ELECTION_2026 = "2026_11_29_GEN"

SOURCES = {
    ELECTION_2023: "Real Decreto 400/2023, de 29 de mayo (anexo)",
    ELECTION_2026: "Real Decreto 806/2026, de 5 de octubre, BOE-A-2026-20742 (anexo)",
}

# prov_code -> (nombre, ccaa_code)
PROVINCES = {
    "01": ("Araba/Álava", "16"), "02": ("Albacete", "08"), "03": ("Alicante/Alacant", "10"),
    "04": ("Almería", "01"), "05": ("Ávila", "07"), "06": ("Badajoz", "11"),
    "07": ("Illes Balears", "04"), "08": ("Barcelona", "09"), "09": ("Burgos", "07"),
    "10": ("Cáceres", "11"), "11": ("Cádiz", "01"), "12": ("Castellón/Castelló", "10"),
    "13": ("Ciudad Real", "08"), "14": ("Córdoba", "01"), "15": ("A Coruña", "12"),
    "16": ("Cuenca", "08"), "17": ("Girona", "09"), "18": ("Granada", "01"),
    "19": ("Guadalajara", "08"), "20": ("Gipuzkoa", "16"), "21": ("Huelva", "01"),
    "22": ("Huesca", "02"), "23": ("Jaén", "01"), "24": ("León", "07"),
    "25": ("Lleida", "09"), "26": ("La Rioja", "17"), "27": ("Lugo", "12"),
    "28": ("Madrid", "13"), "29": ("Málaga", "01"), "30": ("Murcia", "14"),
    "31": ("Navarra", "15"), "32": ("Ourense", "12"), "33": ("Asturias", "03"),
    "34": ("Palencia", "07"), "35": ("Las Palmas", "05"), "36": ("Pontevedra", "12"),
    "37": ("Salamanca", "07"), "38": ("Santa Cruz de Tenerife", "05"), "39": ("Cantabria", "06"),
    "40": ("Segovia", "07"), "41": ("Sevilla", "01"), "42": ("Soria", "07"),
    "43": ("Tarragona", "09"), "44": ("Teruel", "02"), "45": ("Toledo", "08"),
    "46": ("Valencia/València", "10"), "47": ("Valladolid", "07"), "48": ("Bizkaia", "16"),
    "49": ("Zamora", "07"), "50": ("Zaragoza", "02"), "51": ("Ceuta", "18"),
    "52": ("Melilla", "19"),
}

SEATS_2023 = {
    "01": 4, "02": 4, "03": 12, "04": 6, "05": 3, "06": 5, "07": 8, "08": 32, "09": 4,
    "10": 4, "11": 9, "12": 5, "13": 5, "14": 6, "15": 8, "16": 3, "17": 6, "18": 7,
    "19": 3, "20": 6, "21": 5, "22": 3, "23": 5, "24": 4, "25": 4, "26": 4, "27": 4,
    "28": 37, "29": 11, "30": 10, "31": 5, "32": 4, "33": 7, "34": 3, "35": 8, "36": 7,
    "37": 4, "38": 7, "39": 5, "40": 3, "41": 12, "42": 2, "43": 6, "44": 3, "45": 6,
    "46": 16, "47": 5, "48": 8, "49": 3, "50": 7, "51": 1, "52": 1,
}

SEATS_2026 = {**SEATS_2023, "11": 8, "28": 38}

SEATS_BY_ELECTION = {ELECTION_2023: SEATS_2023, ELECTION_2026: SEATS_2026}

# Ceuta y Melilla: se proclama al candidato mas votado (LOREG art. 163.2).
SINGLE_MEMBER = {"51", "52"}

MAJORITIES = {"absoluta": 176, "tres_quintos": 210, "dos_tercios": 234}

# --- Senado -------------------------------------------------------------
# Municipios de las islas menores (INE, codeforspain municipios_islas.csv).
# El resto de municipios de 07, 35 y 38 son Mallorca, Gran Canaria y Tenerife.
ISLAND_MUNICIPALITIES = {
    "formentera": {"07024"},
    "ibiza": {"07026", "07046", "07050", "07048", "07054"},
    "menorca": {"07002", "07064", "07015", "07023", "07032", "07037", "07902", "07052"},
    "fuerteventura": {"35003", "35007", "35014", "35015", "35017", "35030"},
    "lanzarote": {"35004", "35010", "35018", "35024", "35028", "35029", "35034"},
    "la_gomera": {"38002", "38003", "38021", "38036", "38049", "38050"},
    "el_hierro": {"38013", "38901", "38048"},
    "la_palma": {"38007", "38008", "38009", "38014", "38016", "38024", "38027", "38029",
                 "38030", "38033", "38037", "38045", "38047", "38053"},
}
MAIN_ISLAND = {"07": "mallorca", "35": "gran_canaria", "38": "tenerife"}
INSULAR_PROVINCES = set(MAIN_ISLAND)

ISLAND_NAMES = {
    "mallorca": "Mallorca", "menorca": "Menorca", "ibiza": "Ibiza", "formentera": "Formentera",
    "ibiza_formentera": "Ibiza-Formentera", "gran_canaria": "Gran Canaria",
    "fuerteventura": "Fuerteventura", "lanzarote": "Lanzarote", "tenerife": "Tenerife",
    "la_gomera": "La Gomera", "el_hierro": "El Hierro", "la_palma": "La Palma",
}
ISLAND_PROVINCE = {
    "mallorca": "07", "menorca": "07", "ibiza": "07", "formentera": "07", "ibiza_formentera": "07",
    "gran_canaria": "35", "fuerteventura": "35", "lanzarote": "35",
    "tenerife": "38", "la_gomera": "38", "el_hierro": "38", "la_palma": "38",
}


def island_of(cumun: str, election_id: str) -> str | None:
    prov = cumun[:2]
    if prov not in INSULAR_PROVINCES:
        return None
    for island, munis in ISLAND_MUNICIPALITIES.items():
        if cumun in munis:
            if election_id == ELECTION_2023 and island in ("ibiza", "formentera"):
                return "ibiza_formentera"
            return island
    if cumun[2:] in ("999", "998", "000"):  # CERA u otros codigos sin municipio real
        return None
    return MAIN_ISLAND[prov]


def senate_circunscripciones(election_id: str) -> list[dict]:
    """Circunscripciones del Senado: id, nombre, prov_code, escaños y votos maximos por elector."""
    out = []
    for prov, (name, ccaa) in PROVINCES.items():
        if prov in INSULAR_PROVINCES:
            continue
        if prov in SINGLE_MEMBER:
            out.append({"id": prov, "name": name, "prov_code": prov, "ccaa_code": ccaa, "seats": 2, "max_votes": 2})
        else:
            out.append({"id": prov, "name": name, "prov_code": prov, "ccaa_code": ccaa, "seats": 4, "max_votes": 3})
    islands = ["mallorca", "menorca"]
    islands += ["ibiza_formentera"] if election_id == ELECTION_2023 else ["ibiza", "formentera"]
    islands += ["gran_canaria", "fuerteventura", "lanzarote", "tenerife", "la_gomera", "el_hierro", "la_palma"]
    for isl in islands:
        big = isl in ("mallorca", "gran_canaria", "tenerife")
        prov = ISLAND_PROVINCE[isl]
        out.append({"id": isl, "name": ISLAND_NAMES[isl], "prov_code": prov, "ccaa_code": PROVINCES[prov][1],
                    "seats": 3 if big else 1, "max_votes": 2 if big else 1})
    return out
