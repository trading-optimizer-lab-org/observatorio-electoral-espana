"""Fuentes oficiales verificadas el 2026-12-01 y descarga con rutas alternativas.

INE (operaciones API Tempus): 353 = ADRH (Atlas de Distribución de Renta de los Hogares),
463 = CENSOP (Censo de Población anual). Cada indicador tiene una tabla por provincia
(códigos 'DIST-SECC-MUN' en ADRH y 'SECC-MUN-PROV' en el Censo).
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from .parsing import norm_text

USER_AGENT = "observatorio-electoral-espana/0.1 (open data pipeline)"
INE_API = "https://servicios.ine.es/wstempus/js/ES/TABLAS_OPERACION/{op}"

# Rutas oficiales equivalentes para la misma tabla. Si INE bloquea una, se prueba la siguiente.
INE_TABLE_URLS = [
    "https://www.ine.es/jaxiT3/files/t/es/csv_bdsc/{id}.csv",
    "https://ine.es/jaxiT3/files/t/es/csv_bdsc/{id}.csv",
    "https://www.ine.es/jaxiT3/files/t/es/csv_bd/{id}.csv",
    "https://servicios.ine.es/wstempus/csv/ES/DATOS_TABLA/{id}",
]
# Mirror opcional (por ejemplo una GitHub Release con los CSV crudos): {id} se sustituye.
MIRROR_ENV = "SOCIOECO_INE_MIRROR"
# Espera base entre reintentos (2, 4, 8, 16 s). El INE responde a veces 502 o una página HTML.
BACKOFF_S = 2.0

TABLE_SPECS = {
    "adrh_renta": (353, "DIST-SECC-MUN", "Indicadores de renta media y mediana"),
    "adrh_fuente": (353, "DIST-SECC-MUN", "Distribución por fuente de ingresos"),
    "adrh_gini": (353, "DIST-SECC-MUN", "Índice de Gini y Distribución de la renta P80/P20"),
    "adrh_umbral_relativo": (
        353, "DIST-SECC-MUN",
        "Porcentaje de población con ingresos por unidad de consumo por debajo/encima "
        "de determinados umbrales relativos por sexo",
    ),
    "censo_edad": (463, "SECC-MUN-PROV", "Población por sexo y edad (grupos quinquenales)"),
    "censo_nacionalidad": (463, "SECC-MUN-PROV", "Población por sexo y nacionalidad (española/extranjera)"),
    "censo_nacimiento": (463, "SECC-MUN-PROV", "Población por sexo y país de nacimiento (España/extranjero)"),
    "censo_estudios": (463, "SECC-MUN-PROV", "Población de 15 y más años por sexo y nivel de estudios (agrupado)"),
    "adrh_demograficos": (353, "DIST-SECC-MUN", "Indicadores demográficos"),
}
FALLBACK_IDS_FILE = Path(__file__).with_name("table_ids.json")

SEPE_URL = ("https://sede.sepe.gob.es/es/portaltrabaja/resources/sede/datos_abiertos/datos/"
            "Paro_por_municipios_{year}_csv.csv")
SERPAVI_PAGE = "https://www.mivau.gob.es/vivienda/alquila-bien-es-tu-derecho/serpavi"
SERPAVI_FALLBACK_URL = ("https://cdn.mivau.gob.es/portal-web-mivau/vivienda/serpavi/"
                        "2026-03_09_bd_SERPAVI_2011-2024%20-%20DEFINITIVO%20WEB_v2.xlsx")

# Censo de Población y Viviendas 2021: indicadores por sección censal (publicado 2023-06-30).
# Mapa de columnas en https://www.ine.es/censos2021/indicadores_seccen_c2021.xlsx
CENSO2021_INDICADORES_URLS = [
    "https://www.ine.es/censos2021/C2021_Indicadores.csv",
    "https://ine.es/censos2021/C2021_Indicadores.csv",
]

# Seguridad Social: 'Total Afiliados por Régimen', municipios, último día del mes.
SS_AFILIACION_PAGE = (
    "https://www.seg-social.es/wps/portal/wss/internet/EstadisticasPresupuestosEstudios/Estadisticas/"
    "EST8/EST10/EST305/c43ad8ea-fe79-4329-ac8e-e5758f3c4d7a/6609c55f-65e4-4e64-b1ab-8917fce27a84"
)
SS_DOWNLOAD = "https://www.seg-social.es/descarga/es/{code}"


def ss_afiliacion_urls(http: httpx.Client, log: SourceLog, today: dt.date | None = None) -> list[str]:
    """Enlaces de la página oficial (el primero es el último mes); si falla, nombres habituales.

    Los códigos publicados no siguen un patrón fijo (Muni092026, Muni1026, Muni0226R).
    """
    urls: list[str] = []
    try:
        r = http.get(SS_AFILIACION_PAGE)
        r.raise_for_status()
        for code in re.findall(r'href="[^"]*/descarga/es/(Muni[0-9A-Za-z]+)"', r.text):
            url = SS_DOWNLOAD.format(code=code)
            if url not in urls:
                urls.append(url)
    except httpx.HTTPError as e:
        log.add(kind="ss_afiliacion_page", url=SS_AFILIACION_PAGE, ok=False, error=str(e)[:200])
    if urls:
        return urls[:3]
    d = today or dt.date.today()
    for back in range(1, 4):
        y, m = (d.year, d.month - back) if d.month > back else (d.year - 1, d.month - back + 12)
        urls += [SS_DOWNLOAD.format(code=f"Muni{m:02d}{y}"), SS_DOWNLOAD.format(code=f"Muni{m:02d}{y % 100:02d}")]
    return urls


@dataclass
class SourceLog:
    """Registro de cada descarga para el manifest."""
    entries: list[dict] = field(default_factory=list)

    def add(self, **kw) -> None:
        self.entries.append(kw)

    def last_error(self, url: str) -> str:
        return next((e.get("error", "") for e in reversed(self.entries)
                     if e.get("url") == url and not e.get("ok")), "")


def client() -> httpx.Client:
    return httpx.Client(headers={"User-Agent": USER_AGENT}, follow_redirects=True,
                        timeout=httpx.Timeout(60.0, read=300.0))


def discover_table_ids(http: httpx.Client, log: SourceLog) -> dict[str, list[int]]:
    """IDs actuales de tablas por provincia desde la API del INE; si falla, lista verificada guardada."""
    fallback = json.loads(FALLBACK_IDS_FILE.read_text(encoding="utf-8"))
    cache: dict[int, list] = {}
    out: dict[str, list[int]] = {}
    for kind, (op, code, name) in TABLE_SPECS.items():
        if op not in cache:
            url = INE_API.format(op=op)
            try:
                r = http.get(url)
                r.raise_for_status()
                cache[op] = r.json()
                log.add(kind="ine_api", url=url, status=r.status_code, ok=True)
            except (httpx.HTTPError, ValueError) as e:
                cache[op] = []
                log.add(kind="ine_api", url=url, ok=False, error=str(e)[:200])
        ids = sorted(t["Id"] for t in cache[op]
                     if (t.get("Codigo") or "") == code and norm_text(t.get("Nombre")) == norm_text(name))
        out[kind] = ids or fallback[kind]
        if not ids:
            log.add(kind="ine_api_fallback", table_kind=kind, note="usada lista verificada table_ids.json")
    return out


def download(http: httpx.Client, urls: list[str], dest: Path, log: SourceLog, label: str,
             retries: int = 4, validate: Callable[[Path], str | None] | None = None) -> bool:
    """Descarga a disco probando cada URL con reintentos y espera creciente.

    Una respuesta 200 vacía, en HTML (página de error o de límite de peticiones) o que no pasa
    `validate` se trata como fallo temporal: se reintenta y luego se prueba la siguiente URL.
    Devuelve True si alguna funcionó.
    """
    last = ""
    for url in urls:
        for attempt in range(retries):
            try:
                with http.stream("GET", url) as r:
                    if r.status_code != 200:
                        last = f"HTTP {r.status_code}"
                        if r.status_code in (404, 410):
                            break
                        raise httpx.HTTPStatusError(last, request=r.request, response=r)
                    with dest.open("wb") as f:
                        for chunk in r.iter_bytes(1 << 20):
                            f.write(chunk)
                if dest.stat().st_size == 0 or _looks_like_html(dest):
                    last = "respuesta 200 vacía o HTML"
                else:
                    last = validate(dest) if validate else None
                    if last is None:
                        log.add(kind=label, url=url, ok=True, bytes=dest.stat().st_size)
                        return True
            except httpx.HTTPError as e:
                last = str(e)[:200]
            if attempt < retries - 1:
                time.sleep(BACKOFF_S * 2 ** attempt)
    log.add(kind=label, url=urls[0], ok=False, error=last, tried=urls)
    dest.unlink(missing_ok=True)
    return False


def _looks_like_html(path: Path) -> bool:
    with path.open("rb") as f:
        head = f.read(512).lstrip(b"\xef\xbb\xbf").lstrip().lower()
    return head.startswith(b"<!doctype html") or head.startswith(b"<html")


def ine_table_urls(table_id: int) -> list[str]:
    urls = [u.format(id=table_id) for u in INE_TABLE_URLS]
    mirror = os.environ.get(MIRROR_ENV)
    if mirror:
        urls.append(mirror.format(id=table_id))
    return urls


def serpavi_url(http: httpx.Client, log: SourceLog) -> str:
    """Enlace vigente al Excel de SERPAVI publicado en la web del MIVAU."""
    try:
        r = http.get(SERPAVI_PAGE)
        r.raise_for_status()
        links = re.findall(r'href="([^"]*bd_SERPAVI[^"]*\.xlsx)"', r.text, flags=re.I)
        if links:
            link = links[-1]
            if link.startswith("http"):
                return link
            if link.startswith("//"):
                return "https:" + link
            if link.startswith("/"):
                return "https://www.mivau.gob.es" + link
            return "https://" + link
    except httpx.HTTPError as e:
        log.add(kind="serpavi_page", url=SERPAVI_PAGE, ok=False, error=str(e)[:200])
    return SERPAVI_FALLBACK_URL

