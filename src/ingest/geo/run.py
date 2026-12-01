"""python -m ingest.geo.run --output-dir data/processed/geo --web-geo-dir web/site_data/geo

Cartografia ligera en EPSG:4326 para la web y variables geograficas por seccion.

Fuente principal: seccionado censal oficial del INE (ZIP de shapefiles). Municipios
y provincias salen de disolver las secciones, asi las tres capas encajan entre si.
Respaldo: TopoJSON es-atlas (IGN) para municipios y provincias si el INE falla.
Poblacion municipal para `tipo_entorno`: CSV LAU de GISCO/Eurostat (origen INE).
Los ZIP y shapefiles se descargan a un directorio temporal que se borra al terminar.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import httpx

from ingest.geo.features import (
    CANARIAS, CAPITALS, PROV_TO_CCAA, haversine_km, parse_lau_population, round_coords,
    tipo_entorno, topojson_to_features,
)

INE_ZIP = "https://www.ine.es/prodyser/cartografia/seccionado_{year}.zip"
SECCIONADO_YEARS = (2026, 2025, 2024)
SECCIONADO_2023 = 2023
ESATLAS_URLS = ("https://unpkg.com/es-atlas/es/municipalities.json",
                "https://cdn.jsdelivr.net/npm/es-atlas/es/municipalities.json")
LAU_CSV = "https://gisco-services.ec.europa.eu/distribution/v2/lau/csv/LAU_RG_01M_{year}_4326.csv"
LAU_YEARS = (2023, 2021)

MAX_BYTES = {"provincias": 1_000_000, "municipios": 6_000_000}
TOLERANCES = {"provincias": (0.005, 0.01, 0.02, 0.04, 0.08),
              "municipios": (0.0005, 0.001, 0.002, 0.003, 0.005, 0.008, 0.012)}
EQUAL_AREA = "EPSG:3035"

# Secciones por provincia, cargadas bajo demanda por la web.
SECTION_MAX_BYTES = 600_000
SECTION_MAX_BYTES_BIG = {"28": 1_200_000, "08": 1_200_000}
SECTION_TOTAL_MAX = 25_000_000
SECTION_TOLERANCES = (0.00005, 0.0001, 0.00015, 0.0002, 0.0003, 0.0005, 0.0008, 0.0012, 0.002)


class Log:
    def __init__(self) -> None:
        self.attempts: list[dict] = []
        self.limitations: list[str] = []

    def attempt(self, url: str, ok: bool, detail: str = "") -> None:
        self.attempts.append({"url": url, "ok": ok, "detail": detail[:300]})
        print(("OK   " if ok else "FALLO"), url, detail[:200])


def download(url: str, dest: Path, log: Log, timeout: float = 300) -> Path | None:
    for attempt in range(3):
        try:
            with httpx.stream("GET", url, timeout=timeout, follow_redirects=True) as r:
                r.raise_for_status()
                with dest.open("wb") as f:
                    for chunk in r.iter_bytes(1 << 20):
                        f.write(chunk)
            log.attempt(url, True, f"{dest.stat().st_size} bytes")
            return dest
        except (httpx.HTTPError, OSError) as exc:
            if attempt == 2:
                log.attempt(url, False, repr(exc))
    return None


# --- Secciones ----------------------------------------------------------

def _polygonal(g):
    """make_valid puede devolver colecciones con lineas: se quedan solo los poligonos."""
    if g is None or g.geom_type != "GeometryCollection":
        return g
    from shapely.ops import unary_union

    return unary_union([p for p in g.geoms if p.geom_type in ("Polygon", "MultiPolygon")])


def read_seccionado(zip_path: Path):
    import geopandas as gpd
    import pandas as pd

    with zipfile.ZipFile(zip_path) as z:
        shps = [n for n in z.namelist() if n.lower().endswith(".shp")]
    if not shps:
        raise ValueError("el ZIP no contiene shapefiles")
    parts = [gpd.read_file(f"zip://{zip_path.as_posix()}!{s}").to_crs(4326) for s in shps]
    gdf = gpd.GeoDataFrame(pd.concat(parts, ignore_index=True), crs=4326)
    gdf.columns = [c.upper() if c != "geometry" else c for c in gdf.columns]
    out = gpd.GeoDataFrame({
        "cusec": gdf["CUSEC"].astype(str).str.zfill(10),
        "cumun": gdf["CUMUN"].astype(str).str.zfill(5),
        "mun_name": gdf.get("NMUN"),
        "prov_name": gdf.get("NPRO"),
    }, geometry=gdf.geometry.make_valid().apply(_polygonal), crs=4326)
    out["prov_code"] = out["cumun"].str[:2]
    out["ccaa_code"] = out["prov_code"].map(PROV_TO_CCAA)
    if out["cusec"].duplicated().any():  # una seccion partida en varios poligonos
        out = out.dissolve(by="cusec", as_index=False, aggfunc="first")
    return out


def get_sections(tmp: Path, years: tuple[int, ...], log: Log):
    for year in years:
        url = INE_ZIP.format(year=year)
        z = download(url, tmp / f"seccionado_{year}.zip", log)
        if z is None:
            continue
        try:
            gdf = read_seccionado(z)
            log.attempt(url, True, f"{len(gdf)} secciones leidas")
            return gdf, year, url
        except Exception as exc:  # shapefile corrupto o columnas inesperadas: probar el siguiente año
            log.attempt(url, False, f"lectura: {exc!r}")
        finally:
            z.unlink(missing_ok=True)
    return None, None, None


# --- Municipios y provincias -------------------------------------------

def municipalities_from_sections(sec):
    mun = sec.dissolve(by="cumun", as_index=False, aggfunc={"mun_name": "first", "prov_code": "first",
                                                            "prov_name": "first", "ccaa_code": "first"})
    return mun[["cumun", "mun_name", "prov_code", "prov_name", "ccaa_code", "geometry"]]


def municipalities_from_esatlas(tmp: Path, log: Log):
    import geopandas as gpd

    for url in ESATLAS_URLS:
        f = download(url, tmp / "es_atlas.json", log, timeout=120)
        if f is None:
            continue
        topo = json.loads(f.read_text(encoding="utf-8"))
        f.unlink(missing_ok=True)
        mun = gpd.GeoDataFrame.from_features(topojson_to_features(topo, "municipalities"), crs=4326)
        mun["cumun"] = mun["id"].astype(str).str.zfill(5)
        mun["mun_name"] = mun["name"]
        mun["prov_code"] = mun["cumun"].str[:2]
        prov_names = {f["properties"]["id"]: f["properties"].get("name")
                      for f in topojson_to_features(topo, "provinces")}
        mun["prov_name"] = mun["prov_code"].map(prov_names)
        mun["ccaa_code"] = mun["prov_code"].map(PROV_TO_CCAA)
        mun = mun[mun["ccaa_code"].notna()]
        return mun[["cumun", "mun_name", "prov_code", "prov_name", "ccaa_code", "geometry"]], url
    return None, None


def provinces_from_municipalities(mun):
    prov = mun.dissolve(by="prov_code", as_index=False, aggfunc={"prov_name": "first", "ccaa_code": "first"})
    return prov[["prov_code", "prov_name", "ccaa_code", "geometry"]]


# --- Simplificacion y GeoJSON ------------------------------------------

def simplify(gdf, tolerance: float):
    import shapely

    geoms = gdf.geometry.values
    try:  # mantiene los bordes compartidos entre vecinos (sin huecos ni solapes)
        simple = shapely.coverage_simplify(geoms, tolerance)
    except Exception:  # cobertura invalida: simplificacion por geometria
        simple = shapely.simplify(geoms, tolerance, preserve_topology=True)
    return gdf.set_geometry(simple)


def _clean(v):
    return None if isinstance(v, float) and v != v else v


def to_geojson_bytes(gdf, props: list[str]) -> bytes:
    from shapely.geometry import mapping

    feats = []
    for row in gdf.itertuples(index=False):
        geom = mapping(row.geometry)
        geom = {"type": geom["type"], "coordinates": round_coords(geom["coordinates"])}
        p = {k: _clean(getattr(row, k)) for k in props}
        p["is_canarias"] = p["prov_code"] in CANARIAS
        feats.append({"type": "Feature", "properties": p, "geometry": geom})
    return json.dumps({"type": "FeatureCollection", "features": feats}, ensure_ascii=False,
                      separators=(",", ":")).encode("utf-8")


def write_web_layer(gdf, name: str, props: list[str], web_dir: Path) -> dict:
    for tol in TOLERANCES[name]:
        data = to_geojson_bytes(simplify(gdf, tol), props)
        if len(data) <= MAX_BYTES[name]:
            break
    path = web_dir / f"{name}.geojson"
    path.write_bytes(data)
    return {"path": path.as_posix(), "bytes": len(data), "features": len(gdf), "tolerance_deg": tol,
            "under_limit": len(data) <= MAX_BYTES[name], "sha256": hashlib.sha256(data).hexdigest()}


def section_geojson_bytes(cusecs, cumuns, geoms, prov_code: str) -> bytes:
    """GeoJSON minimo de una provincia: cusec y cumun; is_canarias solo en Canarias."""
    from shapely.geometry import mapping

    canarias = prov_code in CANARIAS
    feats = []
    for cusec, cumun, geom in zip(cusecs, cumuns, geoms):
        g = mapping(geom)
        p = {"cusec": cusec, "cumun": cumun}
        if canarias:
            p["is_canarias"] = True
        feats.append({"type": "Feature", "properties": p,
                      "geometry": {"type": g["type"], "coordinates": round_coords(g["coordinates"])}})
    return json.dumps({"type": "FeatureCollection", "prov_code": prov_code, "is_canarias": canarias,
                       "features": feats}, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def write_province_sections(sec, web_dir: Path, year: int | None, start: int = 0) -> dict:
    """Un GeoJSON por provincia en secciones/{prov_code}.geojson mas un index.json."""
    out_dir = web_dir / "secciones"
    out_dir.mkdir(parents=True, exist_ok=True)
    provs = []
    for prov_code, g in sec[["cusec", "cumun", "prov_code", "geometry"]].groupby("prov_code", sort=True):
        g = g.sort_values("cusec")
        limit = SECTION_MAX_BYTES_BIG.get(prov_code, SECTION_MAX_BYTES)
        for tol in SECTION_TOLERANCES[start:]:
            s = simplify(g, tol)
            data = section_geojson_bytes(s["cusec"], s["cumun"], s.geometry, prov_code)
            if len(data) <= limit:
                break
        (out_dir / f"{prov_code}.geojson").write_bytes(data)
        provs.append({"prov_code": prov_code, "n_secciones": len(g), "size_kb": round(len(data) / 1024, 1),
                      "bytes": len(data), "tolerance_deg": tol, "limit_bytes": limit,
                      "under_limit": len(data) <= limit})
    index = {"seccionado_year": year, "crs": "EPSG:4326", "path": "secciones/{prov_code}.geojson",
             "provincias": [{k: p[k] for k in ("prov_code", "n_secciones", "size_kb")} for p in provs]}
    (out_dir / "index.json").write_text(json.dumps(index, ensure_ascii=False, separators=(",", ":")),
                                        encoding="utf-8")
    total = sum(p["bytes"] for p in provs)
    return {"path": out_dir.as_posix(), "files": len(provs), "sections": sum(p["n_secciones"] for p in provs),
            "total_bytes": total, "total_limit_bytes": SECTION_TOTAL_MAX, "under_limit": total <= SECTION_TOTAL_MAX,
            "min_tolerance_deg": SECTION_TOLERANCES[start], "seccionado_year": year, "provinces": provs}


# --- Variables geograficas ---------------------------------------------

def get_population(log: Log) -> tuple[dict[str, int], int | None]:
    for year in LAU_YEARS:
        url = LAU_CSV.format(year=year)
        try:
            r = httpx.get(url, timeout=120, follow_redirects=True)
            r.raise_for_status()
            pop = parse_lau_population(r.text, year)
        except httpx.HTTPError as exc:
            log.attempt(url, False, repr(exc))
            continue
        if len(pop) > 8000:
            log.attempt(url, True, f"{len(pop)} municipios con poblacion")
            return pop, year
        log.attempt(url, False, f"solo {len(pop)} municipios")
    return {}, None


def point_features(gdf, capital_points: dict[str, tuple[float, float]]):
    """area_km2, lat, lon (punto interior) y distancia a la capital de provincia."""
    area = gdf.geometry.to_crs(EQUAL_AREA).area / 1e6
    pts = gdf.geometry.representative_point()
    import pandas as pd

    out = pd.DataFrame(gdf.drop(columns="geometry"))
    out["area_km2"] = area.round(4).values
    out["lat"] = pts.y.round(6).values
    out["lon"] = pts.x.round(6).values
    out["dist_capital_km"] = [
        round(haversine_km(la, lo, *capital_points[p]), 3) if p in capital_points else None
        for la, lo, p in zip(out["lat"], out["lon"], out["prov_code"])
    ]
    return out


def capital_points(mun) -> dict[str, tuple[float, float]]:
    pts = mun.set_index("cumun").geometry.representative_point()
    return {p: (pts[c].y, pts[c].x) for p, c in CAPITALS.items() if c in pts.index}


def write_parquet(df, path: Path) -> dict:
    df.to_parquet(path, index=False, compression="zstd", compression_level=9)
    return {"path": path.as_posix(), "rows": len(df),
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def section_table(sec, mun_info, caps):
    cols = ["cusec", "cumun", "prov_code", "area_km2", "lat", "lon", "tipo_entorno", "dist_capital_km"]
    feat = point_features(sec[["cusec", "cumun", "prov_code", "geometry"]], caps)
    feat["tipo_entorno"] = feat["cumun"].map(mun_info)
    return feat[cols]


# --- Orquestacion -------------------------------------------------------

def run(output_dir: Path, web_dir: Path, with_2023: bool = True) -> dict:
    output_dir.mkdir(parents=True, exist_ok=True)
    web_dir.mkdir(parents=True, exist_ok=True)
    log = Log()
    outputs: dict = {}
    with tempfile.TemporaryDirectory(prefix="geo_ingest_") as tmpdir:
        tmp = Path(tmpdir)
        sec, sec_year, sec_url = get_sections(tmp, SECCIONADO_YEARS, log)
        if sec is not None:
            mun, mun_source = municipalities_from_sections(sec), f"INE seccionado {sec_year} (disuelto)"
        else:
            log.limitations.append("seccionado INE no disponible: sin geo_features_cusec; municipios de es-atlas")
            mun, url = municipalities_from_esatlas(tmp, log)
            mun_source = f"es-atlas (IGN) {url}" if mun is not None else None
        if mun is None:
            raise RuntimeError("ninguna fuente de cartografia municipal disponible")
        prov = provinces_from_municipalities(mun)

        outputs["provincias.geojson"] = write_web_layer(prov, "provincias", ["prov_code", "prov_name", "ccaa_code"], web_dir)
        outputs["municipios.geojson"] = write_web_layer(mun, "municipios", ["cumun", "mun_name", "prov_code"], web_dir)
        for name, info in outputs.items():
            if not info["under_limit"]:
                log.limitations.append(f"{name} supera el limite de tamaño con la tolerancia maxima")

        pop, pop_year = get_population(log)
        if not pop:
            log.limitations.append("sin poblacion municipal: tipo_entorno nulo")
        caps = capital_points(mun)
        mun_feat = point_features(mun, caps)
        mun_feat["poblacion"] = mun_feat["cumun"].map(pop).astype("Int64")
        mun_feat["pop_year"] = pop_year
        mun_feat["tipo_entorno"] = [tipo_entorno(pop.get(c)) for c in mun_feat["cumun"]]
        mun_feat["is_canarias"] = mun_feat["prov_code"].isin(CANARIAS)
        outputs["geo_features_mun.parquet"] = write_parquet(mun_feat, output_dir / "geo_features_mun.parquet")
        tipo = dict(zip(mun_feat["cumun"], mun_feat["tipo_entorno"]))

        if sec is not None:
            outputs["geo_features_cusec.parquet"] = write_parquet(
                section_table(sec, tipo, caps), output_dir / "geo_features_cusec.parquet")
            outputs["geo_features_cusec.parquet"]["seccionado_year"] = sec_year
            for start in range(len(SECTION_TOLERANCES)):  # si el total se pasa, todas mas simplificadas
                info = write_province_sections(sec, web_dir, sec_year, start)
                if info["under_limit"]:
                    break
            outputs["secciones/"] = info
            over = [p["prov_code"] for p in info["provinces"] if not p["under_limit"]]
            if over:
                log.limitations.append(f"secciones por provincia sobre el limite de tamaño: {', '.join(over)}")
            if not info["under_limit"]:
                log.limitations.append("secciones/: el total supera el limite con la tolerancia maxima")
            log.limitations.append(f"secciones/ usa el seccionado {sec_year}: los cusec de 2023 que cambiaron "
                                   "no se pintan sobre este mapa")
            del sec
        else:
            log.limitations.append("sin seccionado INE: no se generan los mapas de secciones por provincia")
        if with_2023:
            sec23, y23, _ = get_sections(tmp, (SECCIONADO_2023,), log)
            if sec23 is not None:
                outputs["geo_features_cusec_2023.parquet"] = write_parquet(
                    section_table(sec23, tipo, caps), output_dir / "geo_features_cusec_2023.parquet")
                outputs["geo_features_cusec_2023.parquet"]["seccionado_year"] = y23
            else:
                log.limitations.append("seccionado 2023 no disponible: usar geo_features_cusec (seccionado reciente)")

    manifest = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "crs": "EPSG:4326",
        "sources": {"secciones": sec_url, "seccionado_year": sec_year, "municipios": mun_source,
                    "provincias": "disolucion de municipios", "poblacion": LAU_CSV.format(year=pop_year) if pop_year else None},
        "attribution": ["Seccionado cedido por el Instituto Nacional de Estadistica",
                        "Poblacion: Eurostat GISCO LAU (origen INE)", "es-atlas: IGN CC-BY 4.0 (solo si se uso de respaldo)"],
        "method": {"simplification": "shapely.coverage_simplify (respaldo: simplify preserve_topology=True)",
                   "coordinate_decimals": 4, "area_crs": EQUAL_AREA,
                   "secciones": "un GeoJSON por provincia con cusec y cumun; tolerancia adaptativa hasta "
                                "600 KB por provincia (1,2 MB Madrid y Barcelona) y 25 MB en total",
                   "lat_lon": "punto interior (representative_point)",
                   "dist_capital_km": "distancia geodesica al punto interior del municipio capital",
                   "tipo_entorno": "por poblacion municipal: rural <= 2.000, intermedio 2.001-10.000, urbano > 10.000",
                   "canarias": "coordenadas reales; propiedad is_canarias para inset en la web"},
        "outputs": outputs,
        "attempts": log.attempts,
        "limitations": log.limitations,
    }
    (output_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2, default=str),
                                              encoding="utf-8")
    return manifest


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--output-dir", type=Path, default=Path("data/processed/geo"))
    ap.add_argument("--web-geo-dir", type=Path, default=Path("web/site_data/geo"))
    ap.add_argument("--skip-2023", action="store_true", help="no descarga el seccionado de 2023")
    args = ap.parse_args(argv)
    m = run(args.output_dir, args.web_geo_dir, with_2023=not args.skip_2023)
    for name, info in m["outputs"].items():
        print(name, {k: v for k, v in info.items() if k != "sha256"})
    for lim in m["limitations"]:
        print("LIMITACION:", lim)
    return 0


if __name__ == "__main__":
    sys.exit(main())
