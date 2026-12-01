// Pestana 4: mapa provincia -> municipio -> seccion censal con Leaflet (canvas) y recuadro de Canarias.
import { load, lib, fmt, esc, notice, options, pills, setPill, color, pname, CCAA, ENTORNO } from "./common.js";

const METRICS = [
  ["winner", "Quién gana"], ["party", "Voto a un partido"], ["participacion", "Participación"],
  ["renta_media", "Renta por persona"], ["delta_renta_5y_pct", "Subida de la renta en 5 años"],
  ["edad_media", "Edad media"], ["pct_65_plus", "Mayores de 65 años"], ["extranjeros_pct", "Población extranjera"],
  ["alquiler_pct", "Viviendas de alquiler"], ["paro_pct", "Paro"],
];
const SOCIO_UNITS = { renta_media: "€", delta_renta_5y_pct: "%", edad_media: "años", pct_65_plus: "%", extranjeros_pct: "%", alquiler_pct: "%", paro_pct: "%" };
const SEQ = ["#f7fbff", "#c6dbef", "#6baed6", "#2171b5", "#08306b"];
const DIV = ["#b2182b", "#ef8a62", "#fddbc7", "#f7f7f7", "#d1e5f0", "#67a9cf", "#2166ac"];

let L = null;
let map = null;
let inset = null;
const layers = { main: null, inset: null, sec: null, secInset: null };
const data = { prov: null, mun: null, provGeo: null, munGeo: null };
const ui = { year: "2026", metric: "winner", party: "PP", level: "prov", secProv: null };
let parties = [];
let secData = null;

function status(msg, kind = "info") {
  document.getElementById("map-status").innerHTML = msg ? notice(msg, kind) : "";
}

// Valor de la metrica para un feature de datos. Devuelve numero, cadena (ganador) o null.
function value(f) {
  if (!f) return null;
  const y = ui.year;
  const pi = parties.indexOf(ui.party);
  switch (ui.metric) {
    case "winner":
      if (y === "delta") return f.winner_2023 && f.winner_2026 ? (f.winner_2023 === f.winner_2026 ? "=" : f.winner_2026) : null;
      return f[`winner_${y}`] ?? null;
    case "party":
      return y === "delta" ? f.delta_pp?.[pi] ?? null : f[`pct_${y}`]?.[pi] ?? null;
    case "participacion":
      return y === "delta" ? f.participacion_delta_pp ?? (f.participacion_2026 != null && f.participacion_2023 != null ? f.participacion_2026 - f.participacion_2023 : null) : f[`participacion_${y}`] ?? null;
    default:
      return f[ui.metric] ?? null;
  }
}

function isDiverging() {
  return (ui.year === "delta" && ["party", "participacion"].includes(ui.metric)) || ui.metric === "delta_renta_5y_pct";
}

// Escala por quintiles (secuencial) o simetrica (divergente) a partir de los valores visibles.
function makeScale(values) {
  const v = values.filter((x) => typeof x === "number" && Number.isFinite(x)).sort((a, b) => a - b);
  if (!v.length) return { color: () => "#e0e0e0", legend: [] };
  if (isDiverging()) {
    const lim = Math.max(Math.abs(v[Math.floor(v.length * 0.02)]), Math.abs(v[Math.ceil(v.length * 0.98) - 1]), 0.5);
    const step = (2 * lim) / DIV.length;
    const col = (x) => DIV[Math.min(DIV.length - 1, Math.max(0, Math.floor((x + lim) / step)))];
    return { color: col, legend: DIV.map((c, i) => [c, `${fmt.num(-lim + i * step)} a ${fmt.num(-lim + (i + 1) * step)}`]) };
  }
  const q = [0.2, 0.4, 0.6, 0.8].map((p) => v[Math.floor(p * (v.length - 1))]);
  const col = (x) => SEQ[q.filter((t) => x > t).length];
  const edges = [v[0], ...q, v[v.length - 1]];
  return { color: col, legend: SEQ.map((c, i) => [c, `${fmt.num(edges[i])} – ${fmt.num(edges[i + 1])}`]) };
}

function fillFor(val, scale) {
  if (val == null) return "#e3e3e3";
  if (ui.metric === "winner") return val === "=" ? "#d9d9d9" : color(val);
  return scale.color(val);
}

function legend(scale, valuesPresent) {
  const el = document.getElementById("map-legend");
  const label = METRICS.find(([k]) => k === ui.metric)[1] + (ui.metric === "party" ? ` · ${pname(ui.party)}` : "");
  let items;
  if (ui.metric === "winner") {
    const ws = [...new Set(valuesPresent.filter((x) => x && x !== "="))];
    items = ws.map((w) => [color(w), pname(w)]);
    if (ui.year === "delta") items = [["#d9d9d9", "Gana el mismo"], ...items.map(([c, n]) => [c, `Ahora gana ${n}`])];
  } else {
    const unit = ["party", "participacion"].includes(ui.metric) ? (ui.year === "delta" ? "puntos" : "%") : SOCIO_UNITS[ui.metric] || "";
    items = scale.legend.map(([c, t]) => [c, `${t} ${unit}`]);
  }
  el.innerHTML = `<div class="title">${esc(label)}${ui.year === "delta" ? " · cambio de 2023 a 2026" : ` · ${ui.year}`}</div>`
    + items.map(([c, t]) => `<div class="item"><span class="sw" style="background:${c}"></span>${esc(t)}</div>`).join("")
    + `<div class="item"><span class="sw" style="background:#e3e3e3"></span>Sin dato</div>`;
}

function tooltip(name, f, extra = "") {
  if (!f) return `<strong>${esc(name)}</strong><br>Sin datos`;
  const y = ui.year === "delta" ? "2026" : ui.year;
  const pct = f[`pct_${y}`] || [];
  const top = parties.map((p, i) => [p, pct[i]]).filter(([p, v]) => v != null && p !== "SUMAR_PODEMOS").sort((a, b) => b[1] - a[1]).slice(0, 5);
  const rows = top.map(([p, v]) => {
    const d = f.delta_pp?.[parties.indexOf(p)];
    return `<tr><td><span class="sw" style="background:${color(p)}"></span>${esc(pname(p))}</td><td>${fmt.pct(v)}</td><td>${d != null ? fmt.pp(d) : ""}</td></tr>`;
  }).join("");
  const socio = [
    f.renta_media != null && `Renta: ${fmt.int(f.renta_media)} €`, f.delta_renta_5y_pct != null && `Renta en 5 años: ${fmt.signed1(f.delta_renta_5y_pct)} %`,
    f.edad_media != null && `Edad media: ${fmt.num(f.edad_media)} años`, f.pct_65_plus != null && `Mayores de 65: ${fmt.pct(f.pct_65_plus)}`,
    f.extranjeros_pct != null && `Extranjeros: ${fmt.pct(f.extranjeros_pct)}`, f.alquiler_pct != null && `Alquiler: ${fmt.pct(f.alquiler_pct)}`,
    f.paro_pct != null && `Paro: ${fmt.pct(f.paro_pct)}`, f.tipo_entorno && (ENTORNO[f.tipo_entorno] || f.tipo_entorno),
  ].filter(Boolean).join(" · ");
  return `<strong>${esc(name)}</strong>${extra}<br>Gana en ${y}: <b>${esc(pname(f[`winner_${y}`] || "—"))}</b>`
    + ` · Participación ${fmt.pct(f[`participacion_${y}`])}${f.participacion_2023 != null && y === "2026" ? ` (en 2023, ${fmt.pct(f.participacion_2023)})` : ""}`
    + `<table>${rows}</table>${socio ? `<div>${esc(socio)}</div>` : ""}`;
}

function styleFn(lookup, scale, weight) {
  return (feat) => ({ fillColor: fillFor(value(lookup(feat)), scale), fillOpacity: 0.85, color: "#ffffff", weight, opacity: 1 });
}

// ---------------------------------------------------------------- capas
function currentBase() {
  if (ui.level === "mun" && data.munGeo && data.mun) {
    return { geo: data.munGeo, feats: data.mun.features, key: "cumun", name: (p, f) => f?.name || p.mun_name || p.cumun, weight: 0.2 };
  }
  return { geo: data.provGeo, feats: data.prov.features, key: "prov_code", name: (p, f) => f?.name || p.prov_name || p.prov_code, weight: 0.8 };
}

function draw() {
  const base = currentBase();
  const lookup = (feat) => base.feats[feat.properties[base.key]];
  let values = base.geo.features.map((g) => value(lookup(g)));
  let secLookup = null;
  if (secData && layers.sec) {
    secLookup = (feat) => secData.features[feat.properties.cusec];
    values = values.concat(layers.secGeo.features.map((g) => value(secLookup(g))));
  }
  const scale = makeScale(values);
  [layers.main, layers.inset].forEach((l) => l && l.remove());
  const make = (filter) => L.geoJSON(base.geo, {
    filter, renderer: L.canvas({ padding: 0.3 }), style: styleFn(lookup, scale, base.weight),
    onEachFeature: (feat, layer) => {
      const f = lookup(feat);
      const p = feat.properties;
      const extra = ui.level === "prov" ? "" : `<br><small>${esc(f?.prov_code ? data.prov?.features?.[f.prov_code]?.name || "" : "")}</small>`;
      layer.bindTooltip(() => tooltip(base.name(p, f), f, extra), { sticky: true, className: "tip" });
      layer.on("click", () => openSections(p.prov_code || String(p.cumun || "").slice(0, 2), feat));
      layer.on("mouseover", () => layer.setStyle({ weight: 2, color: "#1f2933" }));
      layer.on("mouseout", () => layer.setStyle({ weight: base.weight, color: "#ffffff" }));
    },
  });
  layers.main = make(() => true).addTo(map);
  layers.inset = make((f) => f.properties.is_canarias).addTo(inset);
  if (layers.sec) {
    layers.sec.setStyle(styleFn(secLookup, scale, 0.3));
    layers.sec.bringToFront();
    if (layers.secInset) layers.secInset.setStyle(styleFn(secLookup, scale, 0.3));
  }
  legend(scale, values);
}

async function openSections(prov, feat) {
  if (!prov) return;
  if (ui.secProv === prov && layers.sec) {
    if (feat) map.fitBounds(L.geoJSON(feat).getBounds(), { maxZoom: 13 });
    return;
  }
  // Intro y "change" del buscador llegan juntos: no cargar la misma provincia dos veces a la vez.
  if (ui.loadingProv === prov) return;
  ui.loadingProv = prov;
  const provName = data.prov?.features?.[prov]?.name || prov;
  status(`Cargando los barrios de ${esc(provName)}…`);
  const [geo, sd] = await Promise.all([load(`geo/secciones/${prov}.geojson`), load(`secciones_data/${prov}.json`)]);
  ui.loadingProv = null;
  [layers.sec, layers.secInset].forEach((l) => l && l.remove());
  layers.sec = layers.secInset = null;
  secData = null;
  if (!geo || !sd) {
    status(`${esc(provName)}: ${!geo ? "el mapa de barrios" : "los resultados barrio a barrio"} todavía no están publicados. Se sigue viendo por ${ui.level === "mun" ? "municipios" : "provincias"}.`, "warn");
    if (feat) map.fitBounds(L.geoJSON(feat).getBounds());
    return;
  }
  ui.secProv = prov;
  secData = sd;
  layers.secGeo = geo;
  const lookup = (f) => sd.features[f.properties.cusec];
  const opts = {
    renderer: L.canvas({ padding: 0.3 }),
    onEachFeature: (f, layer) => {
      const d = lookup(f);
      const munName = data.mun?.features?.[f.properties.cumun]?.name;
      layer.bindTooltip(() => tooltip(munName || `Municipio ${f.properties.cumun}`, d, `<br><small>Barrio (sección censal ${esc(f.properties.cusec)}) · ${esc(provName)}</small>`), { sticky: true, className: "tip" });
      layer.on("mouseover", () => layer.setStyle({ weight: 1.5, color: "#1f2933" }));
      layer.on("mouseout", () => layer.setStyle({ weight: 0.3, color: "#ffffff" }));
    },
  };
  layers.sec = L.geoJSON(geo, opts).addTo(map);
  if (geo.is_canarias) layers.secInset = L.geoJSON(geo, opts).addTo(inset);
  const missing26 = !sd.elections?.includes("2026_11_29_GEN");
  if (missing26 && ui.year !== "2023" && ["winner", "party", "participacion"].includes(ui.metric)) {
    ui.year = "2023";
    setPill("map-election", "2023");
    status(`${esc(provName)}: ${fmt.int(geo.features.length)} barrios. El 29N 2026 aún no tiene resultados por barrio: mostrando 23J 2023.`, "warn");
  } else {
    status(`${esc(provName)}: ${fmt.int(geo.features.length)} barrios.${missing26 ? " El 29N 2026 aún no tiene resultados barrio a barrio en esta provincia: con 2026 verás «sin dato»." : ""}`, missing26 ? "warn" : "info");
  }
  draw();
  map.fitBounds(feat ? L.geoJSON(feat).getBounds() : layers.sec.getBounds(), { maxZoom: 13 });
}

async function ensureMunicipios() {
  if (data.munGeo && data.mun) return true;
  status("Cargando municipios, puede tardar unos segundos…");
  [data.munGeo, data.mun] = await Promise.all([load("geo/municipios.geojson"), load("map_municipios.json")]);
  status("");
  if (!data.munGeo || !data.mun) {
    status("Los municipios no están publicados todavía; se mantiene el nivel provincial.", "warn");
    return false;
  }
  fillSearch();
  return true;
}

function fillSearch() {
  const opts = Object.entries(data.prov?.features || {}).map(([c, f]) => `<option value="${esc(f.name || c)}">Provincia · ${esc(CCAA[f.ccaa_code] || "")}</option>`);
  if (data.mun) {
    Object.entries(data.mun.features).forEach(([c, f]) => opts.push(`<option value="${esc(f.name || c)} (${c})">Municipio</option>`));
  }
  document.getElementById("map-search-list").innerHTML = opts.join("");
}

async function search(q) {
  q = q.trim().toLowerCase();
  if (!q) return;
  const code = /\((\d{5})\)$/.exec(q)?.[1];
  const prov = Object.entries(data.prov.features).find(([, f]) => (f.name || "").toLowerCase() === q);
  if (prov) {
    const feat = data.provGeo.features.find((g) => g.properties.prov_code === prov[0]);
    return openSections(prov[0], feat);
  }
  if (!data.mun) await ensureMunicipios();
  const mun = code ? [code, data.mun?.features?.[code]] : Object.entries(data.mun?.features || {}).find(([, f]) => (f.name || "").toLowerCase().startsWith(q));
  if (!mun?.[1]) {
    status(`No encuentro «${esc(q)}». Prueba con el nombre oficial de la provincia o del municipio.`, "warn");
    return;
  }
  await openSections(mun[0].slice(0, 2), null);
  const g = data.munGeo?.features.find((x) => x.properties.cumun === mun[0]);
  if (g) map.fitBounds(L.geoJSON(g).getBounds(), { maxZoom: 14 });
}

function resetView() {
  [layers.sec, layers.secInset].forEach((l) => l && l.remove());
  layers.sec = layers.secInset = null;
  secData = null;
  ui.secProv = null;
  status("");
  map.fitBounds([[35.9, -9.4], [43.9, 4.4]]);
  draw();
}

function bindControls() {
  const metricSel = document.getElementById("map-metric");
  metricSel.innerHTML = options(METRICS, ui.metric);
  const partySel = document.getElementById("map-party");
  partySel.innerHTML = options(parties.map((p) => [p, pname(p)]), ui.party);
  const partyWrap = document.getElementById("map-party-wrap");
  partyWrap.hidden = ui.metric !== "party";
  metricSel.onchange = () => {
    ui.metric = metricSel.value;
    partyWrap.hidden = ui.metric !== "party";
    const secOnly = ["pct_65_plus", "extranjeros_pct"].includes(ui.metric);
    const munProvOnly = ["paro_pct", "delta_renta_5y_pct"].includes(ui.metric);
    if (secOnly && !layers.sec) status("Este dato solo existe barrio a barrio: pulsa una provincia para verlo.", "info");
    else if (munProvOnly && layers.sec) status("Este dato solo existe por provincias y municipios; los barrios aparecen como «sin dato».", "info");
    draw();
  };
  partySel.onchange = () => { ui.party = partySel.value; draw(); };
  pills("map-election", [["2023", "2023"], ["2026", "2026"], ["delta", "Cambio"]], ui.year, (v) => { ui.year = v; draw(); }, "Elección");
  const levelPills = () => pills("map-level", [["prov", "Provincias"], ["mun", "Municipios"]], ui.level, async (v) => {
    ui.level = v;
    if (ui.level === "mun" && !(await ensureMunicipios())) {
      ui.level = "prov";
      levelPills();
    }
    draw();
  }, "Detalle");
  levelPills();
  const input = document.getElementById("map-search");
  input.addEventListener("change", () => search(input.value));
  input.addEventListener("keydown", (ev) => { if (ev.key === "Enter") search(input.value); });
  document.getElementById("map-reset").onclick = resetView;
}

export async function init() {
  status("Cargando mapa…");
  const [Lf, provGeo, prov] = await Promise.all([lib("leaflet"), load("geo/provincias.geojson"), load("map_provincias.json")]);
  L = Lf;
  if (!provGeo || !prov) {
    status("El mapa todavía no está publicado.", "empty");
    return;
  }
  data.provGeo = provGeo;
  data.prov = prov;
  parties = prov.parties || [];
  const st = prov.data_status || {};
  if (!prov.features || !Object.keys(prov.features).length) status("Sin resultados provinciales todavía.", "empty");
  else status(st["2026_11_29_GEN"] === "provisional" ? "El 29N 2026 es todavía escrutinio provisional." : "");

  map = L.map("map", { zoomSnap: 0.25, preferCanvas: true, attributionControl: true, minZoom: 4 });
  // CARTO exige clave desde 2026; el lienzo gris claro de Esri funciona sin clave.
  const esri = "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_";
  L.tileLayer(`${esri}Base/MapServer/tile/{z}/{y}/{x}`, {
    attribution: "Teselas &copy; Esri &mdash; Esri, HERE, Garmin, &copy; OpenStreetMap", maxNativeZoom: 16, maxZoom: 18,
  }).addTo(map);
  L.tileLayer(`${esri}Reference/MapServer/tile/{z}/{y}/{x}`, {
    maxNativeZoom: 16, maxZoom: 18, pane: "shadowPane", minZoom: 9,
  }).addTo(map);
  map.fitBounds([[35.9, -9.4], [43.9, 4.4]]);
  inset = L.map("map-canarias", { zoomControl: false, attributionControl: false, dragging: false, scrollWheelZoom: false,
    doubleClickZoom: false, boxZoom: false, keyboard: false, touchZoom: false, preferCanvas: true });
  inset.fitBounds([[27.6, -18.2], [29.45, -13.3]]);
  bindControls();
  fillSearch();
  draw();
}
