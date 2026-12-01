"""Tests de la ingesta electoral sin red: ficheros sinteticos con el formato real de las fuentes."""

import datetime as dt
import io
import zipfile

import pyarrow.parquet as pq
import pytest

from ingest.electoral import build, difusion_29n, mirrors
from ingest.electoral.common import mesa_code, norm_cumun, norm_cusec, norm_dist, norm_prov, write_parquet
from ingest.electoral.infoelectoral_dat import LAYOUTS, NUMERIC, parse_line, parse_mesa_zip
from ingest.electoral.model import ProvinceBatch, UnitBatch
from ingest.electoral.parties import build_mapping, party_family


def fw(kind: str, **vals) -> str:
    """Construye una linea de ancho fijo con las posiciones oficiales de Interior."""
    width = max(s + n for s, n in LAYOUTS[kind].values()) + 5
    line = [" "] * width
    for name, (start, length) in LAYOUTS[kind].items():
        v = vals.get(name, 0 if name in NUMERIC else "")
        text = str(v).zfill(length) if name in NUMERIC else str(v).ljust(length)
        line[start - 1:start - 1 + length] = list(text[:length])
    return "".join(line)


def dat(*lines: str) -> bytes:
    return ("\r\n".join(lines) + "\r\n").encode("latin-1")


# ---------- claves canonicas ----------

def test_normalizacion_claves():
    assert norm_prov(8) == "08"
    assert norm_prov("8.0") == "08"
    assert norm_cumun("28", "79") == "28079"
    assert norm_cumun("28079") == "28079"
    assert norm_cumun("2807") == "02807"
    assert norm_dist("28079", "1") == "2807901"
    assert norm_cusec("28079", "01", "001 ") == "2807901001"
    assert norm_cusec("28079", "01", "1") == "2807901001"
    assert norm_cusec(None, "01", "001") is None
    assert norm_cusec("28079", "01", "ABC") is None
    assert mesa_code("2807901001", "001 ", "A") == "2807901001A"
    assert mesa_code("2807901001", "001B", "A") == "2807901001BA"  # subseccion


# ---------- parser de ancho fijo ----------

def test_parse_line_09():
    line = fw("09", tipo="02", ccaa="12", prov="28", mun="079", dist="01", seccion="001 ",
              mesa="A", censo_ine=700, censo=702, blancos=5, nulos=3, candidaturas=500)
    r = parse_line(line, "09")
    assert (r["prov"], r["mun"], r["dist"], r["seccion"], r["mesa"]) == ("28", "079", "01", "001 ", "A")
    assert (r["censo"], r["blancos"], r["nulos"], r["candidaturas"]) == (702, 5, 3, 500)


def _zip(files: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


def congreso_zip() -> bytes:
    f03 = dat(fw("03", tipo="02", codigo="000001", siglas="PP", denominacion="PARTIDO POPULAR",
                 cab_nac="000001"),
              fw("03", tipo="02", codigo="000002", siglas="PSC", denominacion="PARTIT DELS SOCIALISTES",
                 cab_nac="000003"),
              fw("03", tipo="02", codigo="000003", siglas="PSOE",
                 denominacion="PARTIDO SOCIALISTA OBRERO ESPAÑOL", cab_nac="000003"))
    mesa = dict(tipo="02", ccaa="09", prov="08", mun="019", dist="02")
    f09 = dat(fw("09", **mesa, seccion="001 ", mesa="A", censo=600, blancos=2, nulos=1, candidaturas=400),
              fw("09", **mesa, seccion="001 ", mesa="B", censo=500, blancos=3, nulos=2, candidaturas=300),
              fw("09", **mesa, seccion="002 ", mesa="U", censo=400, blancos=1, nulos=0, candidaturas=200),
              fw("09", tipo="02", ccaa="09", prov="08", mun="999", dist="09", seccion="000 ",
                 mesa="U", censo=9000, blancos=4, nulos=6, candidaturas=90))
    f10 = dat(fw("10", **mesa, seccion="001 ", mesa="A", codigo="000001", votos=150),
              fw("10", **mesa, seccion="001 ", mesa="A", codigo="000002", votos=250),
              fw("10", **mesa, seccion="001 ", mesa="B", codigo="000001", votos=100),
              fw("10", **mesa, seccion="001 ", mesa="B", codigo="000002", votos=200),
              fw("10", **mesa, seccion="002 ", mesa="U", codigo="000001", votos=120),
              fw("10", **mesa, seccion="002 ", mesa="U", codigo="000002", votos=80),
              fw("10", tipo="02", ccaa="09", prov="08", mun="999", dist="09", seccion="000 ",
                 mesa="U", codigo="000001", votos=60))
    f05 = dat(fw("05", tipo="02", prov="08", mun="019", dist="99", nombre="Barcelona"))
    f07 = dat(fw("07", tipo="02", ccaa="09", prov="08", dist_electoral="9", nombre="Barcelona",
                 censo=10500, blancos=10, nulos=9, candidaturas=990, escanos=32),
              fw("07", tipo="02", ccaa="99", prov="99", dist_electoral="9", nombre="Total",
                 censo=1, blancos=1, nulos=1, candidaturas=1))
    f08 = dat(fw("08", tipo="02", ccaa="09", prov="08", dist_electoral="9", codigo="000001",
                 votos=430, electos=14),
              fw("08", tipo="02", ccaa="09", prov="08", dist_electoral="9", codigo="000002",
                 votos=530, electos=18))
    return _zip({"03022307.DAT": f03, "05022307.DAT": f05, "07022307.DAT": f07,
                 "08022307.DAT": f08, "09022307.DAT": f09, "sub/10022307.DAT": f10,
                 "FICHEROS.DOC": b"x"})


def test_parse_mesa_zip_congreso():
    ub, pb = parse_mesa_zip(congreso_zip(), "2023_07_23_GEN", "congreso", "definitive", "test")
    assert ub.n_units == 3  # la fila CERA (municipio 999) no es una unidad territorial
    assert ub.units["cusec"][0] == "0801902001"
    assert ub.units["mesa_code"][2] == "0801902002U"
    assert ub.units["votantes"][0] == 403 and ub.units["validos"][0] == 402
    assert ub.cera_votes == {("08", "PP", None): 60}
    assert ub.mun_names == {"08019": "Barcelona"}
    assert sum(ub.votes["votos"]) == 900
    fam = {p["party_raw"]: p for p in ub.parties}
    assert fam["PSC"]["group_sigla"] == "PSOE"
    assert pb is not None and len(pb.rows) == 2  # el total nacional (prov 99) se descarta
    row = {r["party_raw"]: r for r in pb.rows}
    assert row["PSC"]["escanos"] == 18 and row["PP"]["votos"] == 430
    assert row["PP"]["censo"] == 10500 and row["PP"]["votantes"] == 1009


def test_parse_mesa_zip_senado_resuelve_candidatos():
    f03 = dat(fw("03", tipo="03", codigo="000007", siglas="PP", denominacion="PARTIDO POPULAR",
                 cab_nac="000007"))
    f04 = dat(fw("04", tipo="03", prov="07", dist_electoral="1", senador="001", codigo="000007",
                 nombre="Ana", apellido1="Ruiz", apellido2="Gil", electo="S"))
    m = dict(tipo="03", ccaa="04", prov="07", mun="040", dist="01", seccion="003 ", mesa="A")
    f09 = dat(fw("09", **m, censo=300, blancos=1, nulos=1, candidaturas=200))
    f10 = dat(fw("10", **m, codigo="071001", votos=120))
    ub, pb = parse_mesa_zip(_zip({"03032307.DAT": f03, "04032307.DAT": f04, "09032307.DAT": f09,
                                  "10032307.DAT": f10}), "2023_07_23_GEN", "senado",
                            "definitive", "test")
    assert pb is None
    assert ub.votes["party_raw"] == ["PP"]
    assert ub.votes["candidate_id"] == ["071001"]
    assert ub.votes["candidate_name"] == ["Ana Ruiz Gil"]


def test_parse_mesa_zip_sin_ficheros_falla():
    with pytest.raises(ValueError):
        parse_mesa_zip(_zip({"03022307.DAT": b""}), "x", "congreso", "definitive", "t")


# ---------- JSON de la difusion del 29N ----------

def _esc(partidos, validos=100, blancos=2, nulos=1, censo=150):
    pd = lambda v: {"pro": v, "def": v}  # noqa: E731
    return {"censoNocheEscrutado": pd(censo), "votosTotales": pd(validos + nulos),
            "votosValidos": pd(validos), "votosBlancos": pd(blancos), "votosNulos": pd(nulos),
            "mesasEscrutadas": pd(3), "porcMesasEscrutadas": pd(100.0), "partidos": partidos}


def _party(code, votos, cargos=0, candidatos=None):
    return {"codigo": code, "votos": {"pro": votos, "def": votos + 5},
            "cargos": {"pro": cargos, "def": cargos}, "candidatos": candidatos or []}


CAT = {"7": {"siglas": "PP", "nombre": "PARTIDO POPULAR", "color": "#0556a1"},
       "13": {"siglas": "FA", "nombre": "FRENTE AMPLIO", "color": "#B8D856"}}


def test_parse_province_payload_congreso():
    payload = {
        "scope": {"codigo": "15", "isCircuns": 1, "numMesas": 3,
                  "escrutinio": _esc([_party("7", 60, 2), _party("13", 38, 1),
                                      _party("00", 0)], validos=100)},
        "mapa": [{"codigo": "15001", "nombre": "ABEGONDO",
                  "padres": [{"nivel": 30, "codigo": "15", "isCircuns": 1}],
                  "escrutinio": _esc([_party("7", 60), _party("13", 38)])}],
    }
    ub = UnitBatch("2026_11_29_GEN", "congreso", "provisional", "t", "municipio")
    rows: list = []
    cov = difusion_29n.parse_province_payload(payload, "congreso", CAT, "pro", ub, rows)
    assert ub.units["cumun"] == ["15001"] and ub.units["censo"] == [150]
    assert ub.votes["party_raw"] == ["PP", "FA"] and ub.votes["votos"] == [60, 38]
    assert {r["party_raw"]: r["escanos"] for r in rows} == {"PP": 2, "FA": 1}
    assert cov["municipios"] == 1 and cov["pct_escrutado"] == 100.0


def test_parse_province_payload_senado_islas():
    cand = lambda cid, n, v, e: {"codigo": cid, "nombre": n, "apellido1": "X",  # noqa: E731
                                 "votos": {"pro": v, "def": v}, "cargo": e}
    payload = {"scope": {"codigo": "07", "escrutinio": _esc([_party("7", 0, 0)])}, "mapa": []}
    islands = [
        {"scope": {"codigo": "073", "isCircuns": 1,
                   "escrutinio": _esc([_party("7", 0, 1, [cand("0030007001", "A", 900, True)])])}},
        {"scope": {"codigo": "074", "isCircuns": 1,
                   "escrutinio": _esc([_party("7", 0, 0, [cand("0030007001", "B", 90, False)])])}},
    ]
    ub = UnitBatch("2026_11_29_GEN", "senado", "provisional", "t", "municipio")
    rows: list = []
    difusion_29n.parse_province_payload(payload, "senado", CAT, "pro", ub, rows, islands)
    # mismo codigo de candidato en dos islas: deben quedar como dos candidatos distintos
    assert sorted(r["candidate_id"] for r in rows) == ["073:0030007001", "074:0030007001"]
    assert sum(r["escanos"] for r in rows) == 1


def test_status_y_valores_def():
    assert difusion_29n.status_of({"source": "pro"}) == ("pro", "provisional")
    assert difusion_29n.status_of({"source": "def"}) == ("def", "definitive")
    assert difusion_29n.val({"pro": 1, "def": 2}, "def") == 2
    assert difusion_29n.val({"pro": 1, "def": None}, "def") == 1


def test_province_scopes_y_catalogo():
    nomen = {"amb": [{"elec": 3, "ambitos": [
        {"i": 0, "c": "aa", "co": "1", "l": 1},
        {"i": 1, "c": "bb", "co": "07", "l": 30, "p": [{"l": 1, "p": [0]}]},
        {"i": 2, "c": "cc", "co": "071", "l": 70, "p": [{"l": 30, "p": [1]}]},
    ]}]}
    assert difusion_29n.province_scopes(nomen, 3) == {"07": {"scope": "bb", "islands": ["cc"]}}
    cat = {"elecciones": [{"eleccion": 2, "convocatoria": {"11-26": {"partidos": {
        "1": {"siglas": "PSOE", "nombre": "PSOE", "agrupacion": "1"},
        "41": {"siglas": "PSC", "nombre": "PSC", "agrupacion": "1"}}}}}]}
    assert difusion_29n.party_catalog(cat, 2)["41"]["group_sigla"] == "PSOE"


# ---------- armonizacion de partidos ----------

@pytest.mark.parametrize("raw,name,fam", [
    ("PP", None, "PP"), ("PSC", None, "PSOE"), ("PSdeG-PSOE", None, "PSOE"),
    ("PSE-EE (PSOE)", None, "PSOE"), ("VOX", None, "VOX"), ("SUMAR - COMPROMÍS", None, "SUMAR"),
    ("SUMAR - ECP", None, "SUMAR"), ("COMPROMIS-EUPV-PODEM-ERPV", None, "COMPROMIS"),
    ("FA", "FRENTE AMPLIO", "FRENTE_AMPLIO"), ("COMUNS-FRONT AMPLI", None, "FRENTE_AMPLIO"),
    ("NC-BC, PODEMOS, IU, SUMAR", None, "UPC_CANARIAS"), ("PODEMOS", None, "PODEMOS"),
    ("ERC", None, "ERC"), ("JxCAT - JUNTS", None, "JUNTS"), ("EH Bildu", None, "EH_BILDU"),
    ("EAJ-PNV", None, "PNV"), ("B.N.G.", None, "BNG"), ("CCa", None, "CC"),
    ("CCa-1ºCAN", None, "CC"), ("U.P.N.", None, "UPN"), ("UPN-PP", None, "UPN"),
    ("SALF", None, "SALF"), ("29", "ALTERNATIVA MALAGUEÑA", "OTROS"),
    # Senado 2026: coaliciones cruzadas ERC / EH Bildu; Senado 2023: ECP en Cataluna.
    ("ERC-EH BILDU", None, "ERC"), ("EH BILDU-ERC", None, "EH_BILDU"),
    ("ECP", "SUMAR - EN COMÚ PODEM - SUMAR", "SUMAR"),
    ("PSOE-SUMAR-ENTESA", "ENTESA PEL PROGRÉS DE CATALUNYA", "PSOE"),
    ("COMPROMÍS", None, "COMPROMIS"), ("COMPROMIS - SUMAR", None, "SUMAR"),
])
def test_party_family(raw, name, fam):
    assert party_family(raw, name) == fam


def test_build_mapping_agrupacion_y_color():
    m = build_mapping([
        {"party_raw": "ECP-GUANYEM", "party_name": "EN COMU", "group_sigla": "SUMAR"},
        {"party_raw": "PP", "party_name": "PARTIDO POPULAR", "color": "#0556a1"},
        {"party_raw": "PP", "party_name": "otra"},
        {"party_raw": "XYZ", "party_name": "Partido X", "color": "rojo"},
    ])
    by = {r["party_raw"]: r for r in m}
    assert by["ECP-GUANYEM"]["party_family"] == "SUMAR"
    assert by["PP"]["color_hex"] == "#0556A1" and by["PP"]["party_name"] == "PARTIDO POPULAR"
    assert by["XYZ"]["color_hex"] == "#9E9E9E"


# ---------- hoja oficial de Interior ----------

def test_parse_interior_xlsx():
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Elecciones Congreso"])
    ws.append(["Fecha", "Código Elección", "Tipo Elección", "Descripción", "1 - Araba/Álava",
               "28 - Madrid", "Total Escaños Nacional"])
    d = dt.datetime(2023, 7, 23)
    for desc, a, b in [("Electores", 260, 5000), ("Votantes", 170, 3500),
                       ("Votos válidos", 168, 3450), ("Votos nulos", 2, 50),
                       ("Votos en blanco", 1, 20), ("Votos (PARTIDO POPULAR - PP)", 50, 1500),
                       ("Escaños (PARTIDO POPULAR - PP)", 1, 16),
                       ("Votos (CAMINANDO JUNTOS - CJ - CO_CAND 13)", 0, 3),
                       ("Votos (SUMAR - SUMAR)", 0, 0), ("Escaños (SUMAR - SUMAR)", 0, 0)]:
        ws.append([d, 2, "Congreso", desc, a, b, None])
    ws.append([dt.datetime(2019, 11, 10), 2, "Congreso", "Votos (PARTIDO POPULAR - PP)", 9, 9, None])
    buf = io.BytesIO()
    wb.save(buf)
    pb = mirrors.parse_interior_xlsx(buf.getvalue(), "congreso", "2023_07_23_GEN",
                                     dt.date(2023, 7, 23), "t")
    rows = {(r["prov_code"], r["party_raw"]): r for r in pb.rows}
    assert set(rows) == {("01", "PP"), ("28", "PP"), ("28", "CJ")}  # SUMAR a cero se descarta
    assert rows[("28", "PP")]["escanos"] == 16 and rows[("28", "PP")]["censo"] == 5000
    assert rows[("01", "PP")]["votos"] == 50 and pb.vote_scope == "total"


def test_split_party_label():
    assert mirrors.split_party_label("ALMERIENSES - REGIONALISTAS - ALM") == ("ALMERIENSES - REGIONALISTAS", "ALM")
    assert mirrors.split_party_label("CAMINANDO JUNTOS - CJ - CO_CAND 96") == ("CAMINANDO JUNTOS", "CJ")


# ---------- agregacion y esquemas Parquet ----------

def _batch():
    ub, pb = parse_mesa_zip(congreso_zip(), "2023_07_23_GEN", "congreso", "definitive", "test")
    build.FAMILIES.update({"PP": "PP", "PSC": "PSOE"})
    return ub, pb


def test_agregacion_y_esquemas(tmp_path):
    ub, pb = _batch()
    mesa = build.aggregate(ub, "mesa")
    sec = build.aggregate(ub, "seccion")
    mun = build.aggregate(ub, "municipio")
    assert mesa.schema == build.schema_for("mesa")
    assert sec.schema == build.schema_for("seccion")
    assert mun.schema == build.schema_for("municipio")
    assert mesa.num_rows == 6 and sec.num_rows == 4 and mun.num_rows == 2
    s = {(r["cusec"], r["party_raw"]): r for r in sec.to_pylist()}
    assert s[("0801902001", "PP")]["votos"] == 250 and s[("0801902001", "PP")]["censo"] == 1100
    m = {r["party_raw"]: r for r in mun.to_pylist()}
    assert m["PSC"]["votos"] == 530 and m["PSC"]["party_family"] == "PSOE"
    assert m["PP"]["mun_name"] == "Barcelona" and m["PP"]["ccaa_code"] == "09"
    assert m["PP"]["vote_scope"] == "resident" and m["PP"]["votantes"] == 909
    for t, level in [(mesa, "mesa"), (sec, "seccion"), (mun, "municipio")]:
        assert set(len(x) for x in t["cusec"].to_pylist() if x) <= {10}
        path = tmp_path / f"{level}.parquet"
        write_parquet(t, path)
        meta = pq.ParquetFile(path).metadata
        assert meta.row_group(0).column(0).compression == "ZSTD"
        assert pq.read_table(path).schema == build.schema_for(level)


def test_tabla_provincial_cera_y_escanos():
    ub, pb = _batch()
    prov, method = build.province_table(pb, ub)
    assert prov.schema == build.schema_for("provincia")
    r = {x["party_raw"]: x for x in prov.to_pylist()}
    assert r["PP"]["cera_votos"] == 60 and r["PSC"]["cera_votos"] == 0
    assert r["PSC"]["escanos_oficiales"] == 18
    assert r["PP"]["prov_name"] == "Barcelona" and r["PP"]["ccaa_name"] == "Cataluña"
    assert r["PP"]["vote_scope"] == "total" and method.startswith("directo")


def test_tabla_provincial_cera_por_diferencia():
    ub = UnitBatch("2026_11_29_GEN", "congreso", "definitive", "t", "municipio")
    ub.add_unit(unit_id="15001", prov_code="15", cumun="15001", censo=10, votantes=8,
                validos=8, blancos=0, nulos=0)
    ub.add_vote(unit_id="15001", party_raw="PP", votos=8)
    pb = ProvinceBatch("2026_11_29_GEN", "congreso", "definitive", "t", "total", rows=[
        {"prov_code": "15", "party_raw": "PP", "votos": 11, "escanos": 1, "censo": 14,
         "votantes": 11, "validos": 11, "blancos": 0, "nulos": 0}])
    prov, method = build.province_table(pb, ub)
    assert prov.to_pylist()[0]["cera_votos"] == 3 and method.startswith("diferencia")


def test_tabla_provincial_sin_fuente_provincial():
    ub, _ = _batch()
    prov, method = build.province_table(None, ub)
    r = {x["party_raw"]: x for x in prov.to_pylist()}
    assert r["PP"]["votos"] == 370 and r["PP"]["escanos_oficiales"] is None
    assert r["PP"]["vote_scope"] == "resident" and "no disponible" in method


def test_reconcile_siglas_entre_fuentes():
    known = {("08", "SUMAR - ECP"), ("08", "JxCAT - JUNTS"), ("15", "PSdeG-PSOE"), ("08", "PP")}
    rows = [{"prov_code": "08", "party_raw": "ECP"}, {"prov_code": "08", "party_raw": "JUNTS"},
            {"prov_code": "15", "party_raw": "PSDEG-PSOE"}, {"prov_code": "08", "party_raw": "PP"},
            {"prov_code": "08", "party_raw": "XYZ"}]
    out = [r["party_raw"] for r in build.reconcile_siglas(rows, known)]
    assert out == ["SUMAR - ECP", "JxCAT - JUNTS", "PSdeG-PSOE", "PP", "XYZ"]


def test_official_casing():
    ub = UnitBatch("2023_07_23_GEN", "congreso", "definitive", "t", "mesa")
    ub.add_vote(unit_id="u", party_raw="JXCAT - JUNTS", votos=1)
    ub.add_vote(unit_id="u", party_raw="PP", votos=1)
    ub.cera_votes = {("08", "JXCAT - JUNTS", None): 4}
    build.official_casing(ub, {"JxCAT - JUNTS", "PP"})
    assert ub.votes["party_raw"] == ["JxCAT - JUNTS", "PP"]
    assert ub.cera_votes == {("08", "JxCAT - JUNTS", None): 4}


def test_build_mapping_no_depende_del_orden():
    a = {"party_raw": "ECP", "party_name": "EN COMU"}
    b = {"party_raw": "ECP", "party_name": "EN COM" + chr(0xFFFD), "group_sigla": "SUMAR"}
    assert build_mapping([a, b]) == build_mapping([b, a])
    assert build_mapping([a, b])[0]["party_family"] == "SUMAR"
    assert build_mapping([b, a])[0]["party_name"] == "EN COMU"


def test_cera_insular_no_se_duplica():
    f03 = dat(fw("03", tipo="03", codigo="000007", siglas="PP", denominacion="PARTIDO POPULAR",
                 cab_nac="000007"))
    f04 = dat(fw("04", tipo="03", prov="35", dist_electoral="1", senador="001", codigo="000007",
                 nombre="Ana", apellido1="Ruiz"))
    m = dict(tipo="03", ccaa="05", prov="35", mun="016", dist="01", seccion="001 ", mesa="A")
    cera = dict(tipo="03", ccaa="05", prov="35", mun="999", seccion="000 ", mesa="U")
    f09 = dat(fw("09", **m, censo=10, candidaturas=5))
    f10 = dat(fw("10", **m, codigo="351001", votos=5),
              fw("10", **cera, dist="01", codigo="351001", votos=7),   # CERA de la isla
              fw("10", **cera, dist="09", codigo="351001", votos=7))   # repetido como total
    ub, _ = parse_mesa_zip(_zip({"03032307.DAT": f03, "04032307.DAT": f04, "09032307.DAT": f09,
                                 "10032307.DAT": f10}), "2023_07_23_GEN", "senado",
                           "definitive", "test")
    assert ub.cera_votes == {("35", "PP", "351001"): 7}


# ---------- fallback ELECTORAL_PREVIOUS_DIR (403 en GitHub Actions) ----------

def _run_main(monkeypatch, out_dir, with_2026: bool):
    import json

    from ingest.electoral import run

    def g23(client, att):
        ub, pb = parse_mesa_zip(congreso_zip(), "2023_07_23_GEN", "congreso", "definitive", "t")
        return [{"election_id": "2023_07_23_GEN", "chamber": "congreso", "units": ub,
                 "province": pb},
                {"election_id": "2023_07_23_GEN", "chamber": "senado", "units": None,
                 "province": None}]

    def g26(client, att, raw):
        out = []
        for chamber in ("congreso", "senado"):
            ub = pb = None
            if with_2026 and chamber == "congreso":
                ub, pb = parse_mesa_zip(congreso_zip(), "2026_11_29_GEN", chamber,
                                        "provisional", "t")
            out.append({"election_id": "2026_11_29_GEN", "chamber": chamber, "units": ub,
                        "province": pb})
        return out, {}

    monkeypatch.setattr(run, "new_client", lambda: None)
    monkeypatch.setattr(run, "fetch_difusion", lambda c, a: None)
    monkeypatch.setattr(run, "ingest_2023", g23)
    monkeypatch.setattr(run, "ingest_2026", g26)
    assert run.main(["--output-dir", str(out_dir)]) == 0
    return json.loads((out_dir / "manifest.json").read_text(encoding="utf-8"))


def _groups(path):
    t = pq.read_table(path, columns=["election_id", "chamber"])
    return {(r["election_id"], r["chamber"]) for r in t.to_pylist()}


def test_previous_dir_preserva_convocatoria_bloqueada(tmp_path, monkeypatch):
    prev, out = tmp_path / "prev", tmp_path / "out"
    monkeypatch.delenv("ELECTORAL_PREVIOUS_DIR", raising=False)
    _run_main(monkeypatch, prev, with_2026=True)
    assert ("2026_11_29_GEN", "congreso") in _groups(prev / "results_mesa.parquet")
    prev_rows = {n: pq.read_table(prev / n).num_rows
                 for n in ("results_mesa.parquet", "results_seccion.parquet",
                           "results_municipio.parquet", "results_provincia.parquet")}

    # Segunda ejecucion: el 29N responde 403 (sin datos en vivo); el 23J si llega.
    monkeypatch.setenv("ELECTORAL_PREVIOUS_DIR", str(prev))
    manifest = _run_main(monkeypatch, out, with_2026=False)
    preserved = manifest["preserved_from_previous_release"]
    assert [(p["election_id"], p["chamber"]) for p in preserved] == [
        ("2026_11_29_GEN", "congreso")]
    assert preserved[0]["live_finest_level"] is None
    assert preserved[0]["previous_finest_level"] == "mesa"
    cov = {(c["election_id"], c["chamber"]): c for c in manifest["coverage"]}
    assert cov[("2026_11_29_GEN", "congreso")]["preserved_from_previous_release"] is True
    # Mismas filas que la release anterior: el 23J en vivo no se duplica y el 29N se conserva.
    for name, n in prev_rows.items():
        assert pq.read_table(out / name).num_rows == n, name
        assert pq.read_table(out / name).schema == pq.read_table(prev / name).schema
    assert ("2026_11_29_GEN", "congreso") in _groups(out / "results_provincia.parquet")
    pm = pq.read_table(out / "party_mapping.parquet").column("party_raw").to_pylist()
    assert {"PP", "PSC"} <= set(pm)


def test_previous_dir_no_pisa_datos_en_vivo_mejores(tmp_path, monkeypatch):
    prev, out = tmp_path / "prev", tmp_path / "out"
    monkeypatch.delenv("ELECTORAL_PREVIOUS_DIR", raising=False)
    _run_main(monkeypatch, prev, with_2026=False)
    monkeypatch.setenv("ELECTORAL_PREVIOUS_DIR", str(prev))
    manifest = _run_main(monkeypatch, out, with_2026=True)
    assert manifest["preserved_from_previous_release"] == []
    assert ("2026_11_29_GEN", "congreso") in _groups(out / "results_mesa.parquet")


def test_previous_dir_reclasifica_familias(tmp_path):
    import pyarrow as pa

    from ingest.electoral import previous

    schema = build.schema_for("provincia")
    rows = [{"election_id": "2026_11_29_GEN", "chamber": "senado", "data_status": "provisional",
             "prov_code": "08", "party_raw": "ERC-EH BILDU", "party_family": "EH_BILDU",
             "party_name": "ESQUERRA REPUBLICANA - EH BILDU", "candidate_id": "08:1",
             "votos": 100},
            {"election_id": "2026_11_29_GEN", "chamber": "senado", "data_status": "provisional",
             "prov_code": "20", "party_raw": "EH BILDU-ERC", "party_family": "EH_BILDU",
             "party_name": None, "candidate_id": "20:1", "votos": 50},
            {"election_id": "2026_11_29_GEN", "chamber": "senado", "data_status": "provisional",
             "prov_code": "28", "party_raw": "AGRUP-X", "party_family": "SUMAR",
             "party_name": "AGRUPACION X", "candidate_id": "28:1", "votos": 5}]
    prev_prov = pa.Table.from_pylist([{f.name: r.get(f.name) for f in schema} for r in rows],
                                     schema=schema)
    pm_schema = pa.schema([(c, pa.string()) for c in
                           ("party_raw", "party_family", "party_name", "color_hex")])
    prev_pm = pa.Table.from_pylist([
        {"party_raw": "ERC-EH BILDU", "party_family": "EH_BILDU", "party_name": "ERC - EH BILDU",
         "color_hex": "#FF4D5A"},
        {"party_raw": "EH BILDU-ERC", "party_family": "EH_BILDU", "party_name": "EH BILDU - ERC",
         "color_hex": "#8CB500"},
        {"party_raw": "AGRUP-X", "party_family": "SUMAR", "party_name": "AGRUPACION X",
         "color_hex": "#FF0B57"}], schema=pm_schema)
    prev = tmp_path / "prev"
    prev.mkdir()
    write_parquet(prev_prov, prev / "results_provincia.parquet")
    write_parquet(prev_pm, prev / "party_mapping.parquet")
    live = {name: build.empty_table(level) for level, name in previous.LEVEL_FILES}
    live["party_mapping.parquet"] = pm_schema.empty_table()
    out, _, preserved = previous.merge_previous(live, [], prev,
                                                [("2026_11_29_GEN", "senado")])
    assert [(p["election_id"], p["chamber"]) for p in preserved] == [("2026_11_29_GEN", "senado")]
    fam = {r["party_raw"]: r["party_family"] for r in out["results_provincia.parquet"].to_pylist()}
    assert fam == {"ERC-EH BILDU": "ERC", "EH BILDU-ERC": "EH_BILDU", "AGRUP-X": "SUMAR"}
    pm = {r["party_raw"]: r["party_family"] for r in out["party_mapping.parquet"].to_pylist()}
    assert pm == fam
