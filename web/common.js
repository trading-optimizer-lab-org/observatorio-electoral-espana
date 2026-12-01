// Utilidades compartidas: carga diferida con cache, librerias por CDN, formato y etiquetas.
export const E23 = "2023_07_23_GEN";
export const E26 = "2026_11_29_GEN";
export const ELECTIONS = [E23, E26];
export const YEAR = { [E23]: "2023", [E26]: "2026" };
export const LABEL = { [E23]: "23J 2023", [E26]: "29N 2026" };
export const REPO = "trading-optimizer-lab-org/observatorio-electoral-espana";
export const RELEASE_URL = `https://github.com/${REPO}/releases/tag/data-latest`;
export const RELEASE_DL = `https://github.com/${REPO}/releases/download/data-latest/`;

export const CCAA = {
  "01": "Andalucía", "02": "Aragón", "03": "Asturias", "04": "Illes Balears", "05": "Canarias",
  "06": "Cantabria", "07": "Castilla y León", "08": "Castilla-La Mancha", "09": "Cataluña",
  "10": "Comunitat Valenciana", "11": "Extremadura", "12": "Galicia", "13": "Comunidad de Madrid",
  "14": "Región de Murcia", "15": "Navarra", "16": "País Vasco", "17": "La Rioja", "18": "Ceuta", "19": "Melilla",
};
export const ENTORNO = { urbano: "Urbano", intermedio: "Intermedio", rural: "Rural" };

const FALLBACK_COLORS = {
  PP: "#1d84ce", PSOE: "#e30613", VOX: "#63be21", SUMAR: "#e51c55", PODEMOS: "#6c2a76", ERC: "#ffb232",
  JUNTS: "#00c3b2", EH_BILDU: "#2bbfa4", PNV: "#4aae4a", BNG: "#76b3dd", CC: "#ffd700", UPN: "#0d4c8c",
  SALF: "#5b5b5b", SUMAR_PODEMOS: "#a3195b", OTROS: "#9e9e9e", ABSTENCION: "#c8c8c8", PARTICIPACION: "#455a64",
};
const NICE_NAMES = { EH_BILDU: "EH Bildu", SUMAR_PODEMOS: "Sumar + Podemos", ABSTENCION: "Abstención",
  OTROS: "Otros", PARTICIPACION: "Participación", JUNTS: "Junts", PODEMOS: "Podemos", SUMAR: "Sumar" };

// party_info de overview.json; se rellena en app.js al arrancar.
export const state = { partyInfo: {}, overview: null, manifest: null };

export function color(p) {
  return state.partyInfo[p]?.color || FALLBACK_COLORS[p] || "#9e9e9e";
}
export function pname(p) {
  if (NICE_NAMES[p]) return NICE_NAMES[p];
  const n = state.partyInfo[p]?.name;
  return n && n.length <= 28 ? n : p;
}

const cache = new Map();
// Devuelve el JSON o null si no existe (404) para degradar con gracia.
export function load(path) {
  if (!cache.has(path)) {
    cache.set(path, fetch(`site_data/${path}`).then((r) => {
      if (!r.ok) return null;
      return r.json();
    }).catch(() => null));
  }
  return cache.get(path);
}

const libs = new Map();
function addScript(src) {
  return new Promise((ok, ko) => {
    const s = document.createElement("script");
    s.src = src;
    s.async = true;
    s.onload = ok;
    s.onerror = () => ko(new Error(`No se pudo cargar ${src}`));
    document.head.appendChild(s);
  });
}
export function lib(name) {
  if (libs.has(name)) return libs.get(name);
  let p;
  if (name === "plotly") {
    p = addScript("https://cdn.plot.ly/plotly-2.35.2.min.js").then(() => window.Plotly);
  } else if (name === "leaflet") {
    const css = document.createElement("link");
    css.rel = "stylesheet";
    css.href = "https://unpkg.com/leaflet@1.9.4/dist/leaflet.css";
    document.head.appendChild(css);
    p = addScript("https://unpkg.com/leaflet@1.9.4/dist/leaflet.js").then(() => window.L);
  }
  libs.set(name, p);
  return p;
}

export async function plot(el, data, layout = {}, config = {}) {
  const Plotly = await lib("plotly");
  const base = {
    font: { family: "Inter, system-ui, sans-serif", size: 12, color: "#1f2933" },
    paper_bgcolor: "rgba(0,0,0,0)", plot_bgcolor: "rgba(0,0,0,0)",
    margin: { l: 60, r: 20, t: 30, b: 50 }, hoverlabel: { font: { family: "Inter, system-ui, sans-serif" } },
    legend: { orientation: "h", y: -0.18 },
  };
  const node = typeof el === "string" ? document.getElementById(el) : el;
  if (!node._fullLayout) node.innerHTML = ""; // quita avisos de "sin datos" previos
  return Plotly.react(node, data, { ...base, ...layout },
    { responsive: true, displaylogo: false, locale: "es", modeBarButtonsToRemove: ["lasso2d", "select2d"], ...config });
}

const nf0 = new Intl.NumberFormat("es-ES", { maximumFractionDigits: 0 });
const nf1 = new Intl.NumberFormat("es-ES", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
const nf2 = new Intl.NumberFormat("es-ES", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
export const fmt = {
  int: (v) => (v == null ? "—" : nf0.format(v)),
  pct: (v, d = 1) => (v == null ? "—" : `${(d === 2 ? nf2 : nf1).format(v)} %`),
  pp: (v) => (v == null ? "—" : `${v > 0 ? "+" : ""}${nf1.format(v)} pp`),
  num: (v, d = 1) => (v == null ? "—" : (d === 0 ? nf0 : d === 2 ? nf2 : nf1).format(v)),
  signed: (v) => (v == null ? "—" : `${v > 0 ? "+" : ""}${nf0.format(v)}`),
};

export function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

// Etiquetas epistemicas visibles.
const EPI = {
  observed: ["epi-obs", "🟢 Dato real observado"],
  bounds_exact: ["epi-dd", "🔵 Cota matemática exacta (Duncan–Davis)"],
  ecological_inferred: ["epi-rxc", "🟣 Inferencia ecológica RxC (datos reales, sin encuestas)"],
};
export function epi(...levels) {
  return levels.map((l) => (EPI[l] ? `<span class="epi ${EPI[l][0]}">${EPI[l][1]}</span>` : "")).join(" ");
}
export function epiFrom(text) {
  const t = String(text || "");
  const out = [];
  if (t.includes("observed")) out.push("observed");
  if (t.includes("bounds_exact")) out.push("bounds_exact");
  if (t.includes("ecological_inferred")) out.push("ecological_inferred");
  return epi(...out);
}

export function statusBadge(status) {
  if (!status) return `<span class="badge badge-na">sin datos</span>`;
  return status === "definitive"
    ? `<span class="badge badge-def">definitivo</span>`
    : `<span class="badge badge-prov">provisional</span>`;
}
export function unitLabel(u) {
  return { cusec: "sección censal", cumun: "municipio", prov_code: "provincia" }[u] || u || "—";
}

export function notice(msg, kind = "info") {
  return `<div class="notice notice-${kind}">${msg}</div>`;
}
export function empty(el, msg) {
  const node = typeof el === "string" ? document.getElementById(el) : el;
  if (node) node.innerHTML = notice(msg, "empty");
}

export function options(list, selected) {
  return list.map(([v, l]) => `<option value="${esc(v)}"${v === selected ? " selected" : ""}>${esc(l)}</option>`).join("");
}

export function table(headers, rows, cls = "") {
  return `<div class="table-wrap"><table class="${cls}"><thead><tr>${headers.map((h) => `<th>${h}</th>`).join("")}</tr></thead>`
    + `<tbody>${rows.map((r) => `<tr>${r.map((c) => `<td>${c ?? "—"}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
}

export function swatch(p) {
  return `<span class="sw" style="background:${color(p)}"></span>${esc(pname(p))}`;
}

export function deltaCell(v, unit = "pp") {
  if (v == null) return "—";
  const cls = v > 0 ? "up" : v < 0 ? "down" : "";
  return `<span class="${cls}">${unit === "pp" ? fmt.pp(v) : fmt.signed(v)}</span>`;
}

export const VAR_LABELS = {
  renta_neta_media_persona: "Renta neta media por persona", delta_renta_5y_pct: "Variación de la renta en 5 años",
  edad_media: "Edad media", pct_18_29: "% población 18-29", pct_65_plus: "% población 65+",
  pct_extranjeros: "% población extranjera", delta_extranjeros_5y_pp: "Variación de extranjeros en 5 años",
  pct_viviendas_alquiler: "% viviendas en alquiler", pct_viviendas_propiedad: "% viviendas en propiedad",
  pct_estudios_superiores: "% con estudios superiores", tasa_paro_registrado: "Tasa de paro registrado",
  pct_ingresos_pensiones: "% ingresos por pensiones", pct_hogares_unipersonales: "% hogares unipersonales",
  tamano_medio_hogar: "Tamaño medio del hogar", pct_autonomos_reta: "% afiliados autónomos",
  pct_afiliados_agrario: "% afiliados al régimen agrario", densidad_hab_km2: "Densidad de población",
  gini: "Índice de Gini", log_densidad: "Densidad (log)", dist_capital_km: "Distancia a la capital",
  precio_alquiler_m2: "Alquiler €/m²", lat: "Latitud", lon: "Longitud",
};

// Valor de una variable socioeconomica en su unidad. Las pct_/tasa_ llegan como fraccion salvo alreadyPct.
export function fmtVar(v, x, alreadyPct = false) {
  if (x == null) return "—";
  if (v.startsWith("pct_") || v.startsWith("tasa_")) return fmt.pct(alreadyPct ? x : x * 100);
  if (v.startsWith("renta")) return `${fmt.int(x)} €`;
  if (v === "delta_renta_5y_pct") return `${x > 0 ? "+" : ""}${fmt.num(x)} %`;
  if (v === "delta_extranjeros_5y_pp") return fmt.pp(x);
  if (v.startsWith("densidad")) return `${fmt.int(x)} hab/km²`;
  if (v === "edad_media") return `${fmt.num(x)} años`;
  if (v === "dist_capital_km") return `${fmt.int(x)} km`;
  return fmt.num(x, 2);
}

export function rgba(hex, a) {
  const h = hex.replace("#", "");
  const n = parseInt(h.length === 3 ? h.split("").map((c) => c + c).join("") : h, 16);
  return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`;
}
