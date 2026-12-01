"""Parseo puro (sin dependencias) de los CSV del INE (csv_bdsc / csv_bd), SEPE y utilidades.

Formato INE verificado el 2026-12-01 en https://www.ine.es/jaxiT3/files/t/es/csv_bdsc/<id>.csv:
UTF-8 con BOM, separador ';' (csv_bd usa tabulador), números en formato español
("14.781,0" = 14781.0, "772.892" = 772892) y etiquetas territoriales del tipo
"0200101001 Abengibre sección 01001".
"""

from __future__ import annotations

import csv
import re
import unicodedata
from collections.abc import Iterator
from pathlib import Path

_MISSING = {"", ".", "..", "...", "-", "--", "n.d.", "nd", "n.r.", "s.d."}
_CODE_RE = re.compile(r"^\s*(\d+)")
_AGE_RANGE_RE = re.compile(r"(\d+)\s*a\s*(\d+)")
_AGE_OPEN_RE = re.compile(r"(\d+)\s*y\s*mas")


def parse_es_number(value: str | None, decimal: str = ",") -> float | None:
    """Convierte un número en formato español a float. Devuelve None si es secreto o vacío.

    decimal='.' para las tablas del INE exportadas con punto decimal ("34.2").
    """
    if value is None:
        return None
    s = value.strip().replace(" ", "").replace(" ", "")
    if s.lower() in _MISSING or s.startswith("<"):
        return None
    s = s.replace(",", "") if decimal == "." else s.replace(".", "").replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def extract_code(label: str | None, length: int) -> str | None:
    """Extrae el código numérico inicial de una etiqueta INE y exige la longitud exacta."""
    if not label:
        return None
    m = _CODE_RE.match(label)
    if not m or len(m.group(1)) != length:
        return None
    return m.group(1)


def extract_cusec(label: str | None) -> str | None:
    return extract_code(label, 10)


def extract_cumun(label: str | None) -> str | None:
    return extract_code(label, 5)


def norm_text(s: str | None) -> str:
    """Minúsculas sin tildes, BOM ni espacios sobrantes, para comparar etiquetas del INE."""
    if not s:
        return ""
    s = unicodedata.normalize("NFKD", s.replace("﻿", ""))
    s = "".join(c for c in s if not unicodedata.combining(c))
    return " ".join(s.lower().split())


def pct(num: float | None, den: float | None) -> float | None:
    """Porcentaje num/den*100 acotado a datos válidos; None si no se puede calcular."""
    if num is None or den is None or den <= 0:
        return None
    return 100.0 * num / den


def age_group(label: str) -> tuple[int, int | None] | None:
    """'De 15 a 19 años' -> (15, 19); '100 y más años' -> (100, None); total -> None."""
    t = norm_text(label)
    m = _AGE_RANGE_RE.search(t)
    if m:
        return int(m.group(1)), int(m.group(2))
    m = _AGE_OPEN_RE.search(t)
    if m:
        return int(m.group(1)), None
    return None


def detect_encoding(path: Path) -> str:
    head = _read_head(path)
    if head.startswith(b"\xef\xbb\xbf"):
        return "utf-8-sig"
    try:
        head.decode("utf-8")
        return "utf-8"
    except UnicodeDecodeError as e:
        # Un corte en mitad de un carácter multibyte al final del bloque no es error real.
        if e.start >= len(head) - 4:
            return "utf-8"
        return "cp1252"


def _read_head(path: Path, n: int = 200_000) -> bytes:
    with path.open("rb") as f:
        return f.read(n)


# Nombres de la columna temporal. Verificado el 2026-12-01: las tablas ADRH 30949 y 31183
# traen 'Period' en vez de 'Periodo'.
_PERIOD_NAMES = ("periodo", "period", "ano", "anio", "fecha")


class IneFormatError(ValueError):
    """CSV del INE sin la estructura esperada (cabecera sin periodo, HTML, vacío...)."""

    def __init__(self, msg: str, header: list[str]):
        super().__init__(f"{msg}; cabecera={header!r}")
        self.header = header


def ine_csv_layout(first_line: str) -> tuple[str, list[str], int]:
    """Separador, cabeceras normalizadas e índice del periodo. Lanza IneFormatError si no cuadra."""
    sep = "\t" if first_line.count("\t") > first_line.count(";") else ";"
    header = next(csv.reader([first_line.strip("\r\n")], delimiter=sep), [])
    names = [norm_text(h) for h in header]
    idx_per = next((names.index(n) for n in _PERIOD_NAMES if n in names), None)
    if idx_per is None or len(names) < 2:
        raise IneFormatError("CSV INE sin columna de periodo", header)
    return sep, names, idx_per


_DOT_DECIMAL_RE = re.compile(r"\d\.(\d{1,2}|\d{4,})$")


def ine_decimal(values: list[str]) -> str:
    """',' (formato español) salvo que la muestra traiga punto decimal y ninguna coma.

    Verificado el 2026-12-01: las tablas ADRH 30949 y 31183 publican "34.2" (punto decimal);
    el resto usa "34,2" y "772.892" (punto de miles, siempre en grupos de 3 cifras).
    """
    vals = [v.strip() for v in values]
    if any("," in v for v in vals):
        return ","
    return "." if any(_DOT_DECIMAL_RE.search(v) for v in vals) else ","


def check_ine_csv(path: Path) -> str | None:
    """None si el fichero es un CSV del INE legible; si no, el motivo con las cabeceras."""
    try:
        with path.open("r", encoding=detect_encoding(path), newline="") as f:
            ine_csv_layout(f.readline())
    except (IneFormatError, OSError, UnicodeDecodeError) as e:
        return str(e)[:300]
    return None


def iter_ine_csv(path: Path) -> Iterator[dict]:
    """Recorre un CSV del INE fila a fila sin cargarlo entero.

    Devuelve dicts con: seccion (etiqueta), municipio (etiqueta), dims (lista de las
    dimensiones no territoriales normalizadas, en orden), sexo (normalizado o ''),
    year (int o None), value (float o None).
    """
    enc = detect_encoding(path)
    with path.open("r", encoding=enc, newline="") as f:
        sep, names, idx_per = ine_csv_layout(f.readline())
        sample = [line.rsplit(sep, 1)[-1] for _, line in zip(range(5000), f)]
        decimal = ine_decimal(sample)
        f.seek(0)
        f.readline()
        idx_sec = names.index("secciones") if "secciones" in names else None
        idx_mun = names.index("municipios") if "municipios" in names else None
        idx_sex = names.index("sexo") if "sexo" in names else None
        idx_val = len(names) - 1
        geo = {"provincias", "municipios", "distritos", "secciones", "sexo", *_PERIOD_NAMES}
        idx_dims = [i for i, n in enumerate(names[:-1]) if n not in geo]
        for row in csv.reader(f, delimiter=sep):
            if len(row) < len(names):
                continue
            per = row[idx_per].strip()
            yield {
                "seccion": row[idx_sec] if idx_sec is not None else "",
                "municipio": row[idx_mun] if idx_mun is not None else "",
                "dims": [norm_text(row[i]) for i in idx_dims],
                "sexo": norm_text(row[idx_sex]) if idx_sex is not None else "",
                "year": int(per[:4]) if per[:4].isdigit() else None,
                "value": parse_es_number(row[idx_val], decimal),
            }


def iter_sepe_csv(path: Path) -> Iterator[dict]:
    """Recorre el CSV 'Paro_por_municipios_<año>_csv.csv' del SEPE.

    Verificado el 2026-12-01: cp1252, primera línea de título, separador ';',
    columnas 'Código mes' (AAAAMM), 'Codigo Municipio' (5 dígitos) y
    'total Paro Registrado'; los valores pequeños se publican como '<5'.
    """
    enc = detect_encoding(path)
    with path.open("r", encoding=enc, newline="") as f:
        reader = csv.reader(f, delimiter=";")
        idx = None
        for row in reader:
            names = [norm_text(c) for c in row]
            if idx is None:
                if "codigo municipio" in names and "total paro registrado" in names:
                    idx = (
                        next(i for i, n in enumerate(names) if n.startswith("codigo mes")),
                        names.index("codigo municipio"),
                        names.index("total paro registrado"),
                    )
                continue
            if len(row) <= max(idx):
                continue
            mes, mun = row[idx[0]].strip(), row[idx[1]].strip()
            if not (mes.isdigit() and len(mes) == 6):
                continue
            if mun.isdigit() and len(mun) < 5:
                mun = mun.zfill(5)
            if not (mun.isdigit() and len(mun) == 5):
                continue
            yield {"month": mes, "cumun": mun, "parados": parse_es_number(row[idx[2]])}


def _plain_number(value: str | None) -> float | None:
    """Número con punto decimal (formato del fichero de indicadores del Censo 2021)."""
    if value is None or not value.strip():
        return None
    try:
        return float(value)
    except ValueError:
        return None


def iter_censo2021_indicadores(path: Path) -> Iterator[dict]:
    """Recorre C2021_Indicadores.csv del INE (Censo de Población y Viviendas 2021 por sección).

    Verificado el 2026-12-01: UTF-8, separador ',', punto decimal, columnas
    ccaa,cpro,cmun,dist,secc y t1_1..t22_5. Según indicadores_seccen_c2021.xlsx:
    t19_1 viviendas principales, t20_1 en propiedad, t20_2 en alquiler, t20_3 otro régimen,
    t21_1 total hogares, t22_1 hogares de 1 persona. Secciones pequeñas vienen vacías.
    """
    with path.open("r", encoding=detect_encoding(path), newline="") as f:
        for row in csv.DictReader(f):
            parts = (row.get("cpro", ""), row.get("cmun", ""), row.get("dist", ""), row.get("secc", ""))
            cusec = "".join(p.strip().zfill(n) for p, n in zip(parts, (2, 3, 2, 3)))
            if not (cusec.isdigit() and len(cusec) == 10):
                continue
            yield {"cusec": cusec, **{k: _plain_number(row.get(k)) for k in
                                      ("t19_1", "t20_1", "t20_2", "t20_3", "t21_1", "t22_1")}}
