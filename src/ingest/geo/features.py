"""Funciones puras de la cartografia (sin dependencias pesadas, testeables en local)."""

from __future__ import annotations

import csv
import io
from math import asin, cos, radians, sin, sqrt

# Municipio capital de provincia (codigo INE). Verificado con GISCO LAU 2023.
CAPITALS = {
    "01": "01059", "02": "02003", "03": "03014", "04": "04013", "05": "05019", "06": "06015",
    "07": "07040", "08": "08019", "09": "09059", "10": "10037", "11": "11012", "12": "12040",
    "13": "13034", "14": "14021", "15": "15030", "16": "16078", "17": "17079", "18": "18087",
    "19": "19130", "20": "20069", "21": "21041", "22": "22125", "23": "23050", "24": "24089",
    "25": "25120", "26": "26089", "27": "27028", "28": "28079", "29": "29067", "30": "30030",
    "31": "31201", "32": "32054", "33": "33044", "34": "34120", "35": "35016", "36": "36038",
    "37": "37274", "38": "38038", "39": "39075", "40": "40194", "41": "41091", "42": "42173",
    "43": "43148", "44": "44216", "45": "45168", "46": "46250", "47": "47186", "48": "48020",
    "49": "49275", "50": "50297", "51": "51001", "52": "52001",
}

PROV_TO_CCAA = {
    "01": "16", "02": "08", "03": "10", "04": "01", "05": "07", "06": "11", "07": "04", "08": "09",
    "09": "07", "10": "11", "11": "01", "12": "10", "13": "08", "14": "01", "15": "12", "16": "08",
    "17": "09", "18": "01", "19": "08", "20": "16", "21": "01", "22": "02", "23": "01", "24": "07",
    "25": "09", "26": "17", "27": "12", "28": "13", "29": "01", "30": "14", "31": "15", "32": "12",
    "33": "03", "34": "07", "35": "05", "36": "12", "37": "07", "38": "05", "39": "06", "40": "07",
    "41": "01", "42": "07", "43": "09", "44": "02", "45": "08", "46": "10", "47": "07", "48": "16",
    "49": "07", "50": "02", "51": "18", "52": "19",
}

CANARIAS = {"35", "38"}

# Umbrales clasicos del INE por poblacion municipal.
RURAL_MAX = 2000
INTERMEDIO_MAX = 10000


def tipo_entorno(poblacion: int | None) -> str | None:
    """urbano (> 10.000 hab.), intermedio (2.001-10.000) o rural (<= 2.000)."""
    if poblacion is None:
        return None
    if poblacion <= RURAL_MAX:
        return "rural"
    if poblacion <= INTERMEDIO_MAX:
        return "intermedio"
    return "urbano"


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    dlat, dlon = radians(lat2 - lat1), radians(lon2 - lon1)
    a = sin(dlat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(dlon / 2) ** 2
    return 2 * 6371.0088 * asin(sqrt(a))


def parse_lau_population(text: str, year: int) -> dict[str, int]:
    """Poblacion municipal de España desde el CSV LAU de GISCO (cumun -> habitantes)."""
    col = f"POP_{year}"
    out = {}
    for r in csv.DictReader(io.StringIO(text)):
        if r.get("CNTR_CODE") != "ES":
            continue
        code = r["GISCO_ID"].removeprefix("ES_")
        if len(code) == 5 and code.isdigit() and r.get(col):
            out[code] = int(float(r[col]))
    return out


def topojson_to_features(topo: dict, object_name: str) -> list[dict]:
    """Convierte un objeto TopoJSON (cuantizado o no) en features GeoJSON."""
    tr = topo.get("transform")
    arcs = []
    for arc in topo["arcs"]:
        pts, x, y = [], 0, 0
        for p in arc:
            if tr:
                x, y = x + p[0], y + p[1]
                pts.append([x * tr["scale"][0] + tr["translate"][0], y * tr["scale"][1] + tr["translate"][1]])
            else:
                pts.append([p[0], p[1]])
        arcs.append(pts)

    def ring(idx: list[int]) -> list:
        out = []
        for i in idx:
            pts = arcs[i] if i >= 0 else arcs[~i][::-1]
            out.extend(pts if not out else pts[1:])
        return out

    feats = []
    for g in topo["objects"][object_name]["geometries"]:
        if g["type"] == "Polygon":
            geom = {"type": "Polygon", "coordinates": [ring(r) for r in g["arcs"]]}
        elif g["type"] == "MultiPolygon":
            geom = {"type": "MultiPolygon", "coordinates": [[ring(r) for r in poly] for poly in g["arcs"]]}
        else:
            continue
        feats.append({"type": "Feature", "id": g.get("id"), "properties": {"id": g.get("id"), **g.get("properties", {})},
                      "geometry": geom})
    return feats


def round_coords(obj, ndigits: int = 4):
    """Redondea coordenadas anidadas (4 decimales = ~11 m) para aligerar el GeoJSON."""
    if isinstance(obj, (list, tuple)):
        if obj and isinstance(obj[0], (int, float)):
            return [round(v, ndigits) for v in obj]
        return [round_coords(o, ndigits) for o in obj]
    return obj
