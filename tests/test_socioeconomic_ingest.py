"""Tests del parseo de CSV del INE (csv_bdsc), SEPE y de los cálculos de porcentajes.

Los fixtures replican el formato real verificado el 2026-12-01 (UTF-8 con BOM, ';',
números con punto de miles y coma decimal, etiquetas 'cusec nombre').
"""

from pathlib import Path

import pytest

from ingest.socioeconomic.builders import (
    PCT_COLUMNS,
    build_demografia,
    build_empleo_vivienda,
    build_paro,
    build_renta,
    out_of_range,
    add_delta,
    afiliacion_from_rows,
    collect_tenencia_2021,
)
from ingest.socioeconomic import sources
from ingest.socioeconomic.parsing import (
    IneFormatError,
    age_group,
    check_ine_csv,
    ine_decimal,
    extract_cumun,
    extract_cusec,
    iter_ine_csv,
    norm_text,
    parse_es_number,
    pct,
)

BOM = "﻿"


def _write(tmp_path: Path, name: str, text: str, encoding: str = "utf-8") -> Path:
    p = tmp_path / name
    p.write_bytes(text.encode(encoding))
    return p


# ------------------------------------------------------------------ números

@pytest.mark.parametrize("raw,expected", [
    ("14.781,0", 14781.0),
    ("772.892", 772892.0),
    ("53,3", 53.3),
    ("0", 0.0),
    ("1.234.567,89", 1234567.89),
    ("-2,5", -2.5),
])
def test_parse_es_number(raw, expected):
    assert parse_es_number(raw) == pytest.approx(expected)


@pytest.mark.parametrize("raw", ["", ".", "..", "-", "<5", None, "abc"])
def test_parse_es_number_missing(raw):
    assert parse_es_number(raw) is None


# ------------------------------------------------------------------ códigos

def test_extract_cusec_10_digits():
    assert extract_cusec("0200101001 Abengibre sección 01001") == "0200101001"
    assert extract_cusec("2807901001 Madrid sección 01001") == "2807901001"


def test_extract_cusec_rejects_other_levels():
    assert extract_cusec("0200101 Abengibre distrito 01") is None
    assert extract_cusec("02001 Abengibre") is None
    assert extract_cusec("") is None


def test_extract_cumun_keeps_leading_zero():
    assert extract_cumun("02001 Abengibre") == "02001"
    assert extract_cumun("0200101001 Abengibre sección 01001") is None


def test_norm_text_and_age_group():
    assert norm_text("  Índice de  Gini ") == "indice de gini"
    assert age_group("De 15 a 19 años") == (15, 19)
    assert age_group("100 y más años") == (100, None)
    assert age_group("Todas las edades") is None


def test_pct_bounds():
    assert pct(25, 100) == 25.0
    assert pct(None, 100) is None
    assert pct(5, 0) is None


# ------------------------------------------------------------------ ADRH

ADRH_RENTA = BOM + (
    "Municipios;Distritos;Secciones;Indicadores de renta media y mediana;Periodo;Total\n"
    "02001 Abengibre;;;Renta neta media por persona;2024;14.781,0\n"
    "02001 Abengibre;0200101 Abengibre distrito 01;0200101001 Abengibre sección 01001;"
    "Renta neta media por persona;2024;14.781,0\n"
    "02001 Abengibre;0200101 Abengibre distrito 01;0200101001 Abengibre sección 01001;"
    "Renta neta media por hogar;2024;35.120,5\n"
    "02001 Abengibre;0200101 Abengibre distrito 01;0200101001 Abengibre sección 01001;"
    "Mediana de la renta por unidad de consumo;2024;19.950,0\n"
    "02001 Abengibre;0200101 Abengibre distrito 01;0200101001 Abengibre sección 01001;"
    "Renta neta media por persona;2023;.\n"
)
ADRH_FUENTE = BOM + (
    "Municipios;Distritos;Secciones;Distribución por fuente de ingresos;Periodo;Total\n"
    "02001 Abengibre;0200101 Abengibre distrito 01;0200101001 Abengibre sección 01001;"
    "Fuente de ingreso: salario;2024;53,3\n"
    "02001 Abengibre;0200101 Abengibre distrito 01;0200101001 Abengibre sección 01001;"
    "Fuente de ingreso: pensiones;2024;31,2\n"
    "02001 Abengibre;0200101 Abengibre distrito 01;0200101001 Abengibre sección 01001;"
    "Fuente de ingreso: prestaciones por desempleo;2024;2,4\n"
)
ADRH_GINI = BOM + (
    "Municipios;Distritos;Secciones;Índice de Gini y Distribución de la renta P80/P20;Periodo;Total\n"
    "02001 Abengibre;0200101 Abengibre distrito 01;0200101001 Abengibre sección 01001;"
    "Índice de Gini;2024;29,1\n"
    "02001 Abengibre;0200101 Abengibre distrito 01;0200101001 Abengibre sección 01001;"
    "Distribución de la renta P80/P20;2024;2,8\n"
)
ADRH_RELATIVO = BOM + (
    "Municipios;Distritos;Secciones;Sexo;Distribución de la renta por unidad de consumo;Periodo;Total\n"
    "02001 Abengibre;0200101 Abengibre distrito 01;0200101001 Abengibre sección 01001;Total;"
    "Población con ingresos por unidad de consumo por debajo 60% de la mediana;2024;17,0\n"
    "02001 Abengibre;0200101 Abengibre distrito 01;0200101001 Abengibre sección 01001;Mujeres;"
    "Población con ingresos por unidad de consumo por debajo 60% de la mediana;2024;18,5\n"
    "02001 Abengibre;0200101 Abengibre distrito 01;0200101001 Abengibre sección 01001;Total;"
    "Población con ingresos por unidad de consumo por debajo 40% de la mediana;2024;6,6\n"
)


def test_iter_ine_csv_reads_bom_and_spanish_numbers(tmp_path):
    rows = list(iter_ine_csv(_write(tmp_path, "r.csv", ADRH_RENTA)))
    assert rows[0]["municipio"] == "02001 Abengibre" and rows[0]["seccion"] == ""
    assert rows[1]["value"] == 14781.0 and rows[1]["year"] == 2024
    assert rows[1]["dims"] == ["renta neta media por persona"]
    assert rows[-1]["value"] is None


def test_iter_ine_csv_tab_separated_and_cp1252(tmp_path):
    text = ADRH_GINI.replace(";", "\t").lstrip(BOM)
    rows = list(iter_ine_csv(_write(tmp_path, "g.csv", text, encoding="cp1252")))
    assert rows[0]["dims"] == ["indice de gini"] and rows[0]["value"] == 29.1


def test_build_renta_full_row(tmp_path):
    paths = {
        "adrh_renta": [_write(tmp_path, "a.csv", ADRH_RENTA)],
        "adrh_fuente": [_write(tmp_path, "b.csv", ADRH_FUENTE)],
        "adrh_gini": [_write(tmp_path, "c.csv", ADRH_GINI)],
        "adrh_umbral_relativo": [_write(tmp_path, "d.csv", ADRH_RELATIVO)],
    }
    rows = {(r["cusec"], r["year"]): r for r in build_renta(paths)}
    r = rows[("0200101001", 2024)]
    assert (r["cumun"], r["prov_code"]) == ("02001", "02")
    assert r["renta_neta_media_persona"] == 14781.0
    assert r["renta_neta_media_hogar"] == 35120.5
    assert r["renta_mediana_uc"] == 19950.0
    assert (r["gini"], r["p80_p20"]) == (29.1, 2.8)
    assert (r["pct_ingresos_salarios"], r["pct_ingresos_pensiones"], r["pct_ingresos_desempleo"]) == (53.3, 31.2, 2.4)
    assert r["tasa_pobreza_60"] == 17.0  # sexo Total, no Mujeres ni umbral 40%
    assert ("0200101001", 2023) not in rows  # solo valores secretos -> sin fila
    assert not out_of_range(list(rows.values()))


# ------------------------------------------------------------------ Censo anual

AGES = ["De 0 a 4 años", "De 5 a 9 años", "De 10 a 14 años", "De 15 a 19 años", "De 20 a 24 años",
        "De 25 a 29 años", "De 30 a 34 años", "De 35 a 39 años", "De 40 a 44 años",
        "De 45 a 49 años", "De 50 a 54 años", "De 55 a 59 años", "De 60 a 64 años",
        "De 65 a 69 años", "De 70 a 74 años", "De 75 a 79 años", "De 80 a 84 años",
        "De 85 a 89 años", "De 90 a 94 años", "De 95 a 99 años", "100 y más años"]


def _censo_edad() -> str:
    head = "Provincias;Municipios;Secciones;Sexo;Edad;Periodo;Total\n"
    sec = "45 Toledo;45001 Ajofrín;4500101001 Ajofrín sección 01001"
    mun = "45 Toledo;45001 Ajofrín;"
    lines = [f"{sec};Total;Todas las edades;2026;1.050", f"{sec};Mujeres;Todas las edades;2026;525",
             f"{mun};Total;Todas las edades;2026;1.050"]
    for a in AGES:
        lines.append(f"{sec};Total;{a};2026;50")
        lines.append(f"{mun};Total;{a};2026;50")
    return BOM + head + "\n".join(lines) + "\n"


CENSO_NAC = BOM + (
    "Provincias;Municipios;Secciones;Sexo;Nacionalidad;Periodo;Total\n"
    "45 Toledo;45001 Ajofrín;4500101001 Ajofrín sección 01001;Total;Total;2026;1.050\n"
    "45 Toledo;45001 Ajofrín;4500101001 Ajofrín sección 01001;Total;Española;2026;945\n"
    "45 Toledo;45001 Ajofrín;4500101001 Ajofrín sección 01001;Total;Extranjera;2026;105\n"
    "45 Toledo;45001 Ajofrín;4500101001 Ajofrín sección 01001;Hombres;Extranjera;2026;60\n"
)
CENSO_NACIM = BOM + (
    "Provincias;Municipios;Secciones;Sexo;Lugar de nacimiento;Periodo;Total\n"
    "45 Toledo;45001 Ajofrín;4500101001 Ajofrín sección 01001;Total;Total;2026;1.050\n"
    "45 Toledo;45001 Ajofrín;4500101001 Ajofrín sección 01001;Total;Extranjero;2026;210\n"
)
CENSO_EST = BOM + (
    "Provincias;Municipios;Secciones;Sexo;Nivel de formación alcanzado;Periodo;Total\n"
    "45 Toledo;45001 Ajofrín;4500101001 Ajofrín sección 01001;Total;Total;2024;900\n"
    "45 Toledo;45001 Ajofrín;4500101001 Ajofrín sección 01001;Total;Educación primaria e inferior;2024;300\n"
    "45 Toledo;45001 Ajofrín;4500101001 Ajofrín sección 01001;Total;Educación superior;2024;180\n"
)


def test_build_demografia_percentages(tmp_path):
    paths = {
        "censo_edad": [_write(tmp_path, "e.csv", _censo_edad())],
        "censo_nacionalidad": [_write(tmp_path, "n.csv", CENSO_NAC)],
        "censo_nacimiento": [_write(tmp_path, "b.csv", CENSO_NACIM)],
        "censo_estudios": [_write(tmp_path, "s.csv", CENSO_EST)],
    }
    rows, pob_1564 = build_demografia(paths)
    by = {(r["cusec"], r["year"]): r for r in rows}
    r = by[("4500101001", 2026)]
    total = 1050
    assert r["poblacion_total"] == total and r["cumun"] == "45001" and r["prov_code"] == "45"
    assert r["pct_18_29"] == pytest.approx(100 * (0.4 * 50 + 100) / total)
    assert r["pct_30_44"] == pytest.approx(100 * 150 / total)
    assert r["pct_45_64"] == pytest.approx(100 * 200 / total)
    assert r["pct_65_79"] == pytest.approx(100 * 150 / total)
    assert r["pct_80_plus"] == pytest.approx(100 * 250 / total)
    assert r["pct_65_plus"] == pytest.approx(r["pct_65_79"] + r["pct_80_plus"])
    assert r["pct_mujeres"] == pytest.approx(50.0)
    assert r["pct_extranjeros"] == pytest.approx(10.0)
    assert r["pct_nacidos_extranjero"] == pytest.approx(20.0)
    assert r["edad_media"] == pytest.approx(sum(a * 5 + 2.5 for a in range(21)) / 21)
    assert r["pct_estudios_superiores"] is None  # estudios solo hasta 2024
    r24 = by[("4500101001", 2024)]
    assert r24["pct_estudios_superiores"] == pytest.approx(20.0)
    assert r24["pct_sin_estudios_primaria"] == pytest.approx(100 * 300 / 900)
    assert pob_1564[("45001", 2026)] == 50 * 10  # 10 grupos: 15-19 ... 60-64
    assert not out_of_range(rows)


def test_paro_and_tasa(tmp_path):
    sepe = (";;;;PARO REGISTRADO POR MUNICIPIOS;;;;\n"
            "Código mes ;mes;Código de CA;Comunidad Autónoma;Codigo Provincia;Provincia;"
            "Codigo Municipio; Municipio;total Paro Registrado\n"
            "202601;Enero de 2026;8;Castilla-La Mancha;45;Toledo;45001;Ajofrín;60\n"
            "202602;Febrero de 2026;8;Castilla-La Mancha;45;Toledo;45001;Ajofrín;40\n"
            "202601;Enero de 2026;8;Castilla-La Mancha;45;Toledo;45002;Alameda;<5\n")
    paro, months = build_paro([_write(tmp_path, "sepe.csv", sepe, encoding="cp1252")])
    assert paro[("45001", 2026)] == 50.0
    assert ("45002", 2026) not in paro  # '<5' es secreto: no se inventa
    assert months[2026] == ["202601", "202602"]
    rows = build_empleo_vivienda(paro, {("45001", 2026): 550.0}, {("45001", 2024): 6.2})
    by = {(r["cumun"], r["year"]): r for r in rows}
    assert by[("45001", 2026)]["tasa_paro_registrado"] == pytest.approx(100 * 50 / 550)
    assert by[("45001", 2026)]["precio_alquiler_m2"] is None
    assert by[("45001", 2024)]["precio_alquiler_m2"] == 6.2
    assert by[("45001", 2024)]["tasa_paro_registrado"] is None
    assert all(r["precio_vivienda_m2"] is None for r in rows)


def test_out_of_range_detects_invalid_pct():
    assert "pct_mujeres" in PCT_COLUMNS
    assert out_of_range([{"pct_mujeres": 101.0}, {"pct_mujeres": 50.0}]) == {"pct_mujeres": 1}


# ------------------------------------------------------------------ variaciones a 5 años

def test_add_delta_relative_and_points():
    rows = [
        {"cusec": "0200101001", "year": 2019, "v": 10000.0},
        {"cusec": "0200101001", "year": 2024, "v": 12000.0},
        {"cusec": "0200101002", "year": 2024, "v": 9000.0},  # sin año base
    ]
    rel = {(r["cusec"], r["year"]): r["d"] for r in add_delta(rows, "cusec", "v", "d", relative=True)}
    assert rel[("0200101001", 2024)] == pytest.approx(20.0)
    assert rel[("0200101001", 2019)] is None and rel[("0200101002", 2024)] is None
    pts = add_delta([{"cusec": "x", "year": 2021, "v": 8.0}, {"cusec": "x", "year": 2026, "v": 11.5}],
                    "cusec", "v", "d", relative=False)
    assert pts[1]["d"] == pytest.approx(3.5) and "d" not in rows[0]  # no muta la entrada


def test_build_renta_delta_5y(tmp_path):
    text = BOM + (
        "Municipios;Distritos;Secciones;Indicadores de renta media y mediana;Periodo;Total\n"
        "02001 A;0200101 A distrito 01;0200101001 A sección 01001;Renta neta media por persona;2024;12.000,0\n"
        "02001 A;0200101 A distrito 01;0200101001 A sección 01001;Renta neta media por persona;2019;10.000,0\n"
    )
    rows = {r["year"]: r for r in build_renta({"adrh_renta": [_write(tmp_path, "r.csv", text)]})}
    assert rows[2024]["delta_renta_5y_pct"] == pytest.approx(20.0)
    assert rows[2019]["delta_renta_5y_pct"] is None


def test_build_demografia_delta_extranjeros(tmp_path):
    nac = BOM + (
        "Provincias;Municipios;Secciones;Sexo;Nacionalidad;Periodo;Total\n"
        "45 Toledo;45001 A;4500101001 A sección 01001;Total;Total;2026;1.000\n"
        "45 Toledo;45001 A;4500101001 A sección 01001;Total;Extranjera;2026;120\n"
        "45 Toledo;45001 A;4500101001 A sección 01001;Total;Total;2021;1.000\n"
        "45 Toledo;45001 A;4500101001 A sección 01001;Total;Extranjera;2021;80\n"
    )
    rows, _ = build_demografia({"censo_nacionalidad": [_write(tmp_path, "n.csv", nac)]})
    by = {r["year"]: r for r in rows}
    assert by[2026]["delta_extranjeros_5y_pp"] == pytest.approx(4.0)
    assert by[2021]["delta_extranjeros_5y_pp"] is None


# ------------------------------------------------------------------ hogares y tenencia

C2021 = (
    "ccaa,cpro,cmun,dist,secc,t1_1,t18_1,t19_1,t19_2,t20_1,t20_2,t20_3,t21_1,t22_1\n"
    "13,28,079,01,001,1162,744,564,180,322,193,49,564,230\n"
    "01,04,026,01,001,59,,,,,,,,\n"
)


def test_tenencia_censo_2021(tmp_path):
    ten = collect_tenencia_2021([_write(tmp_path, "c21.csv", C2021)])
    r = ten[("2807901001", 2021)]
    assert r["pct_viviendas_alquiler"] == pytest.approx(100 * 193 / 564)
    assert r["pct_viviendas_propiedad"] == pytest.approx(100 * 322 / 564)
    blank = ten[("0402601001", 2021)]  # sección pequeña con secreto estadístico
    assert blank["pct_viviendas_alquiler"] is None and blank["pct_viviendas_propiedad"] is None


def test_build_demografia_hogares_y_tenencia(tmp_path):
    adrh = BOM + (
        "Municipios;Distritos;Secciones;Indicadores demográficos;Periodo;Total\n"
        "28079 Madrid;2807901 Madrid distrito 01;2807901001 Madrid sección 01001;Tamaño medio del hogar;2021;2,1\n"
        "28079 Madrid;2807901 Madrid distrito 01;2807901001 Madrid sección 01001;"
        "Porcentaje de hogares unipersonales;2021;40,8\n"
        "28079 Madrid;2807901 Madrid distrito 01;2807901001 Madrid sección 01001;Tamaño medio del hogar;2018;2,2\n"
    )
    rows, _ = build_demografia({
        "adrh_demograficos": [_write(tmp_path, "d.csv", adrh)],
        "censo2021_indicadores": [_write(tmp_path, "c21.csv", C2021)],
    })
    by = {(r["cusec"], r["year"]): r for r in rows}
    r = by[("2807901001", 2021)]
    assert r["tamano_medio_hogar"] == pytest.approx(2.1)
    assert r["pct_hogares_unipersonales"] == pytest.approx(40.8)
    assert r["pct_viviendas_alquiler"] == pytest.approx(100 * 193 / 564)
    assert ("2807901001", 2018) not in by  # años previos al Censo anual no crean filas
    assert not out_of_range(rows)


# ------------------------------------------------------------------ afiliación Seguridad Social

AFI_ROWS = [
    ("FECHA DE DATOS: OCTUBRE DE 2026", None, None, None, None, None, None, None, None, None),
    ("PROVINCIA", "MUNICIPIO", "TRAB", "Reg. General(1)", "R. G.- S.E.Agrario", "R. G.- S.E.Hogar",
     "R. E. MAR ", "R. E. T. Autónomos", "R. E. M. Carbón", "TOTAL"),
    ("01 ARABA/ÁLAVA", "01001 ALEGRIA-DULANTZI", "TRAB.", "589", "6", "13", "0", "197", "0", "805"),
    ("01 ARABA/ÁLAVA", "01003 ARAMAIO", "TRAB.", "175", " <5", "9", "0", "50", "0", ">=235"),
    ("28 MADRID", "28079 MADRID", "TRAB.", "1.900.000", "1.200", "60.000", "0", "200.000", "0", "2.161.200"),
    ("NACIONAL", "", "TRAB.", "17978465", "658196", "393386", "61534", "3505943", "752", "22598276"),
]


def test_afiliacion_from_rows():
    period, data = afiliacion_from_rows(AFI_ROWS)
    assert period == (2026, 10)
    assert data["01001"] == {"total": 805.0, "reta": 197.0, "agrario": 6.0}
    assert data["01003"]["total"] is None and data["01003"]["agrario"] is None  # '>=' y '<5'
    assert data["28079"]["total"] == 2161200.0
    assert "NACIONAL" not in data and len(data) == 3


def test_empleo_con_afiliacion():
    _, data = afiliacion_from_rows(AFI_ROWS)
    afi = {(c, 2026): v for c, v in data.items()}
    rows = {r["cumun"]: r for r in build_empleo_vivienda({}, {}, {}, afi)}
    r = rows["01001"]
    assert r["afiliados_total"] == 805 and r["year"] == 2026
    assert r["pct_autonomos_reta"] == pytest.approx(100 * 197 / 805)
    assert r["pct_afiliados_agrario"] == pytest.approx(100 * 6 / 805)
    assert rows["01003"]["afiliados_total"] is None and rows["01003"]["pct_autonomos_reta"] is None
    assert r["precio_vivienda_m2"] is None
    assert not out_of_range(list(rows.values()))


# --- Fallo real en GitHub Actions (2026-12-01): las tablas ADRH 30949 y 31183 traen 'Period'.

def test_ine_csv_header_period_alias(tmp_path):
    # Esas dos tablas también usan punto decimal ("34.2"): no debe leerse como 342.
    text = ADRH_RELATIVO.replace(";Periodo;", ";Period;").replace(",", ".")
    p = _write(tmp_path, "30949.csv", text)
    assert check_ine_csv(p) is None
    rows = build_renta({"adrh_umbral_relativo": [p]})
    assert rows[0]["year"] == 2024 and rows[0]["tasa_pobreza_60"] == pytest.approx(17.0)
    assert not out_of_range(rows)


def test_ine_decimal_detection():
    assert ine_decimal(["34.2", "8.7"]) == "."
    assert ine_decimal(["772.892", "1.526.030", "12"]) == ","
    assert ine_decimal(["14.781,0", "34.2"]) == ","
    assert parse_es_number("34.2", ".") == pytest.approx(34.2)
    assert parse_es_number("1,234.5", ".") == pytest.approx(1234.5)


def test_ine_csv_bom_and_spaces_in_header(tmp_path):
    # BOM duplicado (queda dentro del texto tras decodificar) y espacios/mayúsculas en cabeceras.
    text = BOM + ADRH_RELATIVO.replace(";Periodo;", "; PERIODO ;")
    p = _write(tmp_path, "t.csv", text)
    assert norm_text(BOM + " Año ") == "ano"
    assert [r["year"] for r in iter_ine_csv(p)] == [2024, 2024, 2024]


def test_ine_csv_without_period_is_rejected(tmp_path):
    p = _write(tmp_path, "bad.csv", BOM + "Municipios;Secciones;Total\n02001 A;0200101001 S;1,0\n")
    msg = check_ine_csv(p)
    assert msg and "periodo" in msg and "Secciones" in msg
    with pytest.raises(IneFormatError):
        list(iter_ine_csv(p))


def _client(responses: list[tuple[int, bytes]]):
    httpx = pytest.importorskip("httpx")
    calls = []

    def handler(request):
        status, body = responses[min(len(calls), len(responses) - 1)]
        calls.append(str(request.url))
        return httpx.Response(status, content=body)

    return httpx.Client(transport=httpx.MockTransport(handler)), calls


def test_download_retries_html_200_then_ok(tmp_path, monkeypatch):
    monkeypatch.setattr(sources, "BACKOFF_S", 0)
    good = ADRH_RELATIVO.encode("utf-8")
    http, calls = _client([(200, b"<!DOCTYPE html><html>limite</html>"), (502, b""), (200, good)])
    log = sources.SourceLog()
    dest = tmp_path / "t.csv"
    assert sources.download(http, ["https://x/1.csv"], dest, log, "ine", validate=check_ine_csv)
    assert len(calls) == 3 and dest.read_bytes() == good and log.entries[-1]["ok"]


def test_download_gives_up_on_malformed_and_logs_header(tmp_path, monkeypatch):
    monkeypatch.setattr(sources, "BACKOFF_S", 0)
    http, calls = _client([(200, (BOM + "Municipios;Total\n02001 A;1\n").encode("utf-8"))])
    log = sources.SourceLog()
    dest = tmp_path / "t.csv"
    ok = sources.download(http, ["https://x/1.csv", "https://y/1.csv"], dest, log, "ine",
                          retries=2, validate=check_ine_csv)
    assert not ok and not dest.exists() and len(calls) == 4
    assert "Municipios" in log.last_error("https://x/1.csv")
