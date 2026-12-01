"""Tests de la cartografia ligera.

Las funciones puras se prueban siempre. El pipeline con geometrias se prueba con
un seccionado sintetico (sin red) solo donde geopandas esta instalado (CI).
"""

import json
import zipfile

import pytest

from ingest.geo.features import (
    CAPITALS, PROV_TO_CCAA, haversine_km, parse_lau_population, round_coords, tipo_entorno,
    topojson_to_features,
)


def test_capitals_and_ccaa_cover_52_provinces():
    provs = {f"{i:02d}" for i in range(1, 53)}
    assert set(CAPITALS) == provs == set(PROV_TO_CCAA)
    assert all(c[:2] == p and len(c) == 5 for p, c in CAPITALS.items())
    assert CAPITALS["11"] == "11012" and CAPITALS["33"] == "33044" and CAPITALS["36"] == "36038"


def test_tipo_entorno_thresholds():
    assert tipo_entorno(None) is None
    assert tipo_entorno(150) == "rural"
    assert tipo_entorno(2000) == "rural"
    assert tipo_entorno(2001) == "intermedio"
    assert tipo_entorno(10000) == "intermedio"
    assert tipo_entorno(10001) == "urbano"


def test_haversine_madrid_barcelona():
    # Puerta del Sol - Plaça de Catalunya: unos 505 km en linea recta.
    assert haversine_km(40.4169, -3.7035, 41.3870, 2.1700) == pytest.approx(505, abs=5)
    assert haversine_km(40, -3, 40, -3) == 0


def test_parse_lau_population_only_spain():
    text = ("GISCO_ID,CNTR_CODE,LAU_ID,LAU_NAME,POP_2023,POP_DENS_2023,AREA_KM2,YEAR\n"
            'ES_28079,ES,"28079",Madrid,3340176,5521.0,5521.0,2023\n'
            'ES_42173,ES,"42173",Soria,40033,147.2,147.2,2023\n'
            'PT_1106,PT,"1106",Lisboa,545000,5400,100,2023\n')
    assert parse_lau_population(text, 2023) == {"28079": 3340176, "42173": 40033}


def test_topojson_decode_quantized_square():
    topo = {
        "type": "Topology",
        "transform": {"scale": [0.5, 0.5], "translate": [-4, 40]},
        "arcs": [[[0, 0], [2, 0], [0, 2], [-2, 0], [0, -2]]],
        "objects": {"municipalities": {"type": "GeometryCollection", "geometries": [
            {"type": "Polygon", "arcs": [[0]], "id": "28079", "properties": {"name": "Madrid"}}]}},
    }
    f = topojson_to_features(topo, "municipalities")[0]
    assert f["properties"] == {"id": "28079", "name": "Madrid"}
    assert f["geometry"]["coordinates"][0] == [[-4, 40], [-3, 40], [-3, 41], [-4, 41], [-4, 40]]


def test_topojson_reversed_arc():
    topo = {"arcs": [[[0, 0], [1, 0], [1, 1]], [[1, 1], [0, 1], [0, 0]]],
            "objects": {"o": {"geometries": [{"type": "Polygon", "arcs": [[0, 1]], "id": "a"},
                                             {"type": "Polygon", "arcs": [[~1, ~0]], "id": "b"}]}}}
    a, b = topojson_to_features(topo, "o")
    assert a["geometry"]["coordinates"][0] == [[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]
    assert b["geometry"]["coordinates"][0] == [[0, 0], [0, 1], [1, 1], [1, 0], [0, 0]]


def test_round_coords():
    assert round_coords([[[-3.703512345, 40.41691234]]]) == [[[-3.7035, 40.4169]]]


def test_section_geojson_minimal_properties_and_rounding():
    pytest.importorskip("shapely")
    from shapely.geometry import box

    from ingest.geo.run import section_geojson_bytes

    geoms = [box(-3.703512345, 40.41691234, -3.70, 40.42)]
    mad = json.loads(section_geojson_bytes(["2807901001"], ["28079"], geoms, "28"))
    assert mad["prov_code"] == "28" and mad["is_canarias"] is False
    f = mad["features"][0]
    assert f["properties"] == {"cusec": "2807901001", "cumun": "28079"}
    assert [-3.7035, 40.4169] in f["geometry"]["coordinates"][0]
    tf = json.loads(section_geojson_bytes(["3803801001"], ["38038"], geoms, "38"))
    assert tf["is_canarias"] is True
    assert tf["features"][0]["properties"] == {"cusec": "3803801001", "cumun": "38038", "is_canarias": True}


# --- Pipeline con geometrias (solo CI) ----------------------------------

def _synthetic_seccionado(tmp_path):
    gpd = pytest.importorskip("geopandas")
    from shapely.geometry import box

    rows = []
    tenerife = gpd.GeoSeries([box(-16.27, 28.46, -16.25, 28.48)], crs=4326).to_crs(25830).iloc[0]
    # Madrid capital (2 secciones), otro municipio de Madrid, y Santa Cruz de Tenerife (Canarias).
    for cusec, cumun, nmun, npro, geom in [
        ("2807901001", "28079", "Madrid", "Madrid", box(440000, 4470000, 441000, 4471000)),
        ("2807901002", "28079", "Madrid", "Madrid", box(441000, 4470000, 442000, 4471000)),
        ("2800601001", "28006", "Alcobendas", "Madrid", box(445000, 4485000, 447000, 4487000)),
        ("3803801001", "38038", "Santa Cruz de Tenerife", "Santa Cruz de Tenerife", tenerife),
    ]:
        rows.append({"CUSEC": cusec, "CUMUN": cumun, "CPRO": cumun[:2], "CCA": "00", "NMUN": nmun,
                     "NPRO": npro, "geometry": geom})
    gdf = gpd.GeoDataFrame(rows, crs="EPSG:25830")
    shp_dir = tmp_path / "shp"
    shp_dir.mkdir()
    gdf.to_file(shp_dir / "SECC_CE_20260101.shp")
    zpath = tmp_path / "seccionado_2026.zip"
    with zipfile.ZipFile(zpath, "w") as z:
        for f in shp_dir.iterdir():
            z.write(f, f.name)
    return zpath


def test_pipeline_with_synthetic_sections(tmp_path, monkeypatch):
    zpath = _synthetic_seccionado(tmp_path)
    from ingest.geo import run as georun

    def fake_download(url, dest, log, timeout=300):
        if url.endswith("seccionado_2026.zip"):
            dest.write_bytes(zpath.read_bytes())
            return dest
        log.attempt(url, False, "sin red en el test")
        return None

    def fake_population(log):
        return {"28079": 3340176, "28006": 8000, "38038": 1500}, 2023

    monkeypatch.setattr(georun, "download", fake_download)
    monkeypatch.setattr(georun, "get_population", fake_population)
    out, web = tmp_path / "out", tmp_path / "web"
    georun.run(out, web, with_2023=True)

    import pandas as pd
    sec = pd.read_parquet(out / "geo_features_cusec.parquet")
    assert list(sec.columns) == ["cusec", "cumun", "prov_code", "area_km2", "lat", "lon",
                                 "tipo_entorno", "dist_capital_km"]
    assert len(sec) == 4
    s1 = sec.set_index("cusec").loc["2807901001"]
    assert s1["area_km2"] == pytest.approx(1.0, rel=0.02)
    assert s1["tipo_entorno"] == "urbano"
    assert 39 < s1["lat"] < 42 and -5 < s1["lon"] < -3
    assert s1["dist_capital_km"] < 2
    tf = sec.set_index("cusec").loc["3803801001"]
    assert 28.45 < tf["lat"] < 28.49 and -16.28 < tf["lon"] < -16.24 and tf["tipo_entorno"] == "rural"
    assert sec.set_index("cusec").loc["2800601001", "tipo_entorno"] == "intermedio"

    mun = pd.read_parquet(out / "geo_features_mun.parquet")
    assert set(mun["cumun"]) == {"28079", "28006", "38038"}
    assert mun.set_index("cumun").loc["38038", "is_canarias"]

    prov = json.loads((web / "provincias.geojson").read_text(encoding="utf-8"))
    assert {f["properties"]["prov_code"] for f in prov["features"]} == {"28", "38"}
    p38 = next(f for f in prov["features"] if f["properties"]["prov_code"] == "38")
    assert p38["properties"] == {"prov_code": "38", "prov_name": "Santa Cruz de Tenerife", "ccaa_code": "05",
                                 "is_canarias": True}
    munj = json.loads((web / "municipios.geojson").read_text(encoding="utf-8"))
    assert set(munj["features"][0]["properties"]) == {"cumun", "mun_name", "prov_code", "is_canarias"}

    secdir = web / "secciones"
    assert sorted(f.name for f in secdir.glob("*.geojson")) == ["28.geojson", "38.geojson"]
    s28 = json.loads((secdir / "28.geojson").read_text(encoding="utf-8"))
    assert [f["properties"] for f in s28["features"]] == [
        {"cusec": "2800601001", "cumun": "28006"}, {"cusec": "2807901001", "cumun": "28079"},
        {"cusec": "2807901002", "cumun": "28079"}]
    s38 = json.loads((secdir / "38.geojson").read_text(encoding="utf-8"))
    assert s38["is_canarias"] and s38["features"][0]["properties"]["is_canarias"] is True
    x, y = s38["features"][0]["geometry"]["coordinates"][0][0]
    assert -16.28 < x < -16.24 and 28.45 < y < 28.49 and round(x, 4) == x and round(y, 4) == y
    index = json.loads((secdir / "index.json").read_text(encoding="utf-8"))
    assert index["seccionado_year"] == 2026
    assert [(p["prov_code"], p["n_secciones"]) for p in index["provincias"]] == [("28", 3), ("38", 1)]
    assert all(p["size_kb"] > 0 for p in index["provincias"])

    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    sec_info = manifest["outputs"]["secciones/"]
    assert sec_info["files"] == 2 and sec_info["sections"] == 4 and sec_info["under_limit"]
    assert all(p["under_limit"] for p in sec_info["provinces"])
    assert manifest["sources"]["seccionado_year"] == 2026
    assert manifest["outputs"]["provincias.geojson"]["under_limit"]
    assert any("2023" in lim for lim in manifest["limitations"])
    assert not list(out.glob("*.zip")) and not list(out.glob("*.shp"))
