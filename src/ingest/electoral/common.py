"""Constantes, claves territoriales canonicas y utilidades HTTP/Parquet compartidas."""

from __future__ import annotations

import hashlib
import time
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

ELECTIONS = {
    "2023_07_23_GEN": {"year": "2023", "month": "07", "label": "Generales 23J 2023"},
    "2026_11_29_GEN": {"year": "2026", "month": "11", "label": "Generales 29N 2026"},
}
CHAMBER_CODE = {"congreso": "02", "senado": "03"}

# INE: prov_code -> (prov_name, ccaa_code INE)
PROVINCIAS = {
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
    "49": ("Zamora", "07"), "50": ("Zaragoza", "02"), "51": ("Ceuta", "18"), "52": ("Melilla", "19"),
}
CCAA = {
    "01": "Andalucía", "02": "Aragón", "03": "Principado de Asturias", "04": "Illes Balears",
    "05": "Canarias", "06": "Cantabria", "07": "Castilla y León", "08": "Castilla-La Mancha",
    "09": "Cataluña", "10": "Comunitat Valenciana", "11": "Extremadura", "12": "Galicia",
    "13": "Comunidad de Madrid", "14": "Región de Murcia", "15": "Comunidad Foral de Navarra",
    "16": "País Vasco", "17": "La Rioja", "18": "Ceuta", "19": "Melilla",
}

BROWSER_HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "es-ES,es;q=0.9",
}

NUM_COLS = ["censo", "votantes", "validos", "blancos", "nulos"]


def _digits(value, width: int) -> str | None:
    if value is None:
        return None
    s = str(value).strip()
    if s.endswith(".0"):
        s = s[:-2]
    if not s or not s.isdigit():
        return None
    s = s.zfill(width)
    return s if len(s) == width else None


def norm_prov(value) -> str | None:
    return _digits(value, 2)


def norm_cumun(prov, mun=None) -> str | None:
    """cumun de 5 digitos a partir de (prov, mun3) o de un codigo ya completo."""
    if mun is None:
        return _digits(prov, 5)
    p, m = _digits(prov, 2), _digits(mun, 3)
    return p + m if p and m else None


def norm_dist(cumun, dist) -> str | None:
    d = _digits(dist, 2)
    return cumun + d if cumun and d else None


def norm_cusec(cumun, dist, sec) -> str | None:
    """cusec = cumun(5) + distrito(2) + seccion(3). La seccion de Interior trae 4 caracteres
    ('001 ' o '001B'): solo los 3 primeros forman la seccion censal."""
    d = _digits(dist, 2)
    s = _digits(str(sec).strip()[:3], 3) if sec is not None else None
    return cumun + d + s if cumun and d and s else None


def mesa_code(cusec, sec, mesa) -> str | None:
    """cusec + letra de mesa. Si la seccion trae subseccion (4o caracter), se intercala para
    que el codigo siga siendo unico."""
    if not cusec or not mesa:
        return None
    sub = str(sec)[3:4].strip() if sec is not None and len(str(sec)) > 3 else ""
    return cusec + sub + str(mesa).strip()


def ccaa_of(prov_code):
    info = PROVINCIAS.get(prov_code)
    return info[1] if info else None


def http_get(client, url: str, attempts: int = 3, timeout: float = 120.0):
    """GET con reintentos. Devuelve la respuesta o lanza la ultima excepcion."""
    last = None
    for i in range(attempts):
        try:
            r = client.get(url, timeout=timeout)
            if r.status_code == 200:
                return r
            last = RuntimeError(f"HTTP {r.status_code} en {url}")
            if r.status_code in (401, 403, 404):
                break
        except Exception as exc:  # red caida, timeout, TLS
            last = exc
        time.sleep(1.5 * (i + 1))
    raise last


# *.interior.gob.es no envia el certificado intermedio de la FNMT. Se descarga desde la URL
# AIA del propio certificado y solo se acepta si coincide con esta huella SHA-256 (fijada el
# 2026-12-01; caduca el 2028-06-24). Con eso la cadena se valida contra la raiz FNMT de certifi.
FNMT_INTERMEDIATE_URL = "http://www.cert.fnmt.es/certs/ACCOMP.crt"
FNMT_INTERMEDIATE_SHA256 = "f038421f07f20d63a20d3691e5a178ab8459ebe570c1647b7690554ef23876ab"


def _ssl_context():
    import ssl

    import certifi
    import httpx

    ctx = ssl.create_default_context(cafile=certifi.where())
    try:
        der = httpx.get(FNMT_INTERMEDIATE_URL, timeout=30).content
        if hashlib.sha256(der).hexdigest() == FNMT_INTERMEDIATE_SHA256:
            ctx.load_verify_locations(cadata=ssl.DER_cert_to_PEM_cert(der))
    except Exception:  # sin intermedio: interior.gob.es fallara y se usara otra fuente
        pass
    return ctx


def new_client():
    import httpx

    return httpx.Client(headers=BROWSER_HEADERS, follow_redirects=True, verify=_ssl_context())


def write_parquet(table: pa.Table, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(table, path, compression="zstd", compression_level=9)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()
