// Utilidades compartidas: carga diferida con cache, librerias por CDN, formato, etiquetas y piezas visuales.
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
export const ENTORNO = { urbano: "Ciudades", intermedio: "Zonas intermedias", rural: "Pueblos" };

// Solo de reserva: manda siempre party_info de overview.json.
const FALLBACK_COLORS = {
  PP: "#1d84ce", PSOE: "#e30613", VOX: "#63be21", SUMAR: "#e51c55", FRENTE_AMPLIO: "#b8d856", PODEMOS: "#6c2a76",
  ERC: "#ffb232", JUNTS: "#00c3b2", EH_BILDU: "#2bbfa4", PNV: "#4aae4a", BNG: "#76b3dd", CC: "#ffd700", UPN: "#0d4c8c",
  SALF: "#9d4f2a", SUMAR_PODEMOS: "#a3195b", OTROS: "#9e9e9e", ABSTENCION: "#c8c8c8", PARTICIPACION: "#455a64",
};
const NICE_NAMES = {
  PP: "PP", PSOE: "PSOE", VOX: "Vox", SUMAR: "Sumar", PODEMOS: "Podemos", ERC: "ERC", JUNTS: "Junts", EH_BILDU: "EH Bildu",
  PNV: "PNV", BNG: "BNG", CC: "Coalición Canaria", UPN: "UPN", FRENTE_AMPLIO: "Frente Amplio", SALF: "Se Acabó la Fiesta",
  SUMAR_PODEMOS: "Sumar + Podemos", ABSTENCION: "Abstención", OTROS: "Otros", PARTICIPACION: "Participación",
  ASG: "ASG", AHI: "AHI", "A.H.I.": "AHI", "FRENTE OBRERO": "Frente Obrero", GBAI: "Geroa Bai", CUP: "CUP", EXISTE: "Existe",
  NC: "Nueva Canarias", UPC_CANARIAS: "Unidad del Pueblo Canario", CS: "Ciudadanos", ADELANTE_ANDALUCIA: "Adelante Andalucía",
  COMPROMIS: "Compromís", PACMA: "PACMA",
};
const SMALL = new Set(["de", "del", "la", "las", "el", "los", "y", "e", "por", "en", "para", "dels", "dos", "al"]);
// El escrutinio trae algunos nombres sin tilde: se reponen al pasarlos a tipo titulo.
const ACCENTS = { agrupacion: "agrupación", federacion: "federación", aragon: "aragón", union: "unión", vacios: "vacíos", leon: "león",
  accion: "acción", liberacion: "liberación", democrata: "demócrata", autonomos: "autónomos", pais: "país" };
// Nombre legible: el de NICE_NAMES o, si viene todo en mayusculas con varias palabras, en tipo titulo.
export function cleanName(raw) {
  const t = String(raw ?? "").trim();
  if (NICE_NAMES[t]) return NICE_NAMES[t];
  if (/\s/.test(t) && t === t.toUpperCase() && /[A-ZÁÉÍÓÚÑ]/.test(t)) {
    return t.toLowerCase().split(/\s+/).map((w) => ACCENTS[w] || w)
      .map((w, i) => (i > 0 && SMALL.has(w) ? w : w.charAt(0).toUpperCase() + w.slice(1))).join(" ");
  }
  return t;
}
// Orden izquierda-derecha para el hemiciclo. Un partido nuevo que no este aqui va al centro.
export const IDEOLOGY = ["PODEMOS", "FRENTE_AMPLIO", "SUMAR", "SUMAR_PODEMOS", "EH_BILDU", "BNG", "ERC", "PSOE", "PNV", "JUNTS",
  "CC", "UPN", "PP", "SALF", "VOX"];
export const ideologyRank = (k) => {
  const i = IDEOLOGY.indexOf(k);
  return i < 0 ? IDEOLOGY.indexOf("CC") + 0.5 : i;
};

// party_info de overview.json; se rellena en app.js al arrancar.
export const state = { partyInfo: {}, overview: null, manifest: null };

export function color(p) {
  return state.partyInfo[p]?.color || FALLBACK_COLORS[p] || "#9e9e9e";
}
export function pname(p) {
  if (NICE_NAMES[p]) return NICE_NAMES[p];
  const n = state.partyInfo[p]?.name;
  if (n && n.length <= 28) return cleanName(n);
  return String(p ?? "").replace(/_/g, " ").toLowerCase().replace(/(^|\s)\S/g, (c) => c.toUpperCase());
}
export const isParty = (p) => !["ABSTENCION", "PARTICIPACION", "OTROS"].includes(p);

const cache = new Map();
// Devuelve el JSON o null si no existe (404) para degradar con gracia.
export function load(path) {
  if (!cache.has(path)) {
    cache.set(path, fetch(`site_data/${path}`).then((r) => (r.ok ? r.json() : null)).catch(() => null));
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

const FONT = "Inter, system-ui, sans-serif";
// Ancho a partir del cual un grafico se considera estrecho (movil): etiquetas partidas en lineas y textos mas cortos.
export const isNarrow = (el) => ((typeof el === "string" ? document.getElementById(el) : el)?.clientWidth || 900) < 520;
function wrapLabel(t, max = 15) {
  if (typeof t !== "string" || t.includes("<br>") || t.length <= max) return t;
  const lines = [""];
  t.split(" ").forEach((w) => {
    const last = lines[lines.length - 1];
    if (last && (last + " " + w).length > max) lines.push(w);
    else lines[lines.length - 1] = last ? `${last} ${w}` : w;
  });
  return lines.join("<br>");
}
export async function plot(el, data, layout = {}, config = {}) {
  const Plotly = await lib("plotly");
  const narrow = isNarrow(el);
  const base = {
    separators: ",.",
    font: { family: FONT, size: 13, color: "#1f2933" },
    paper_bgcolor: "rgba(0,0,0,0)", plot_bgcolor: "rgba(0,0,0,0)",
    margin: { l: 60, r: 20, t: 20, b: 50 }, hoverlabel: { font: { family: FONT }, bgcolor: "#fff", bordercolor: "#d8dee6" },
    legend: { orientation: "h", y: -0.15 },
    xaxis: { gridcolor: "#eef1f4", zerolinecolor: "#cfd6de", ...layout.xaxis },
    yaxis: { gridcolor: "#eef1f4", zerolinecolor: "#cfd6de", ticksuffix: layout.yaxis?.automargin ? "  " : "",
      ...(narrow && layout.yaxis?.automargin ? { tickfont: { size: 11.5 } } : {}), ...layout.yaxis },
  };
  const node = typeof el === "string" ? document.getElementById(el) : el;
  if (!node) return null;
  if (!node._fullLayout) node.innerHTML = ""; // quita avisos de "sin datos" previos
  if (narrow) {
    data = data.map((t) => ((t.orientation === "h" || t.type === "heatmap") && Array.isArray(t.y) ? { ...t, y: t.y.map((v) => wrapLabel(v)) } : t));
  }
  // Para lectores de pantalla el grafico es una imagen con el titulo de su tarjeta; las cifras estan en la tabla de debajo.
  const title = node.closest(".card, details")?.querySelector("h2, h3, summary")?.textContent?.trim();
  node.setAttribute("role", "img");
  node.setAttribute("aria-label", title ? `Gráfico: ${title}` : "Gráfico");
  return Plotly.react(node, data, { ...base, ...layout, xaxis: base.xaxis, yaxis: base.yaxis },
    { responsive: true, displaylogo: false, displayModeBar: false, locale: "es", ...config });
}

const nf0 = new Intl.NumberFormat("es-ES", { useGrouping: "always", maximumFractionDigits: 0 });
const nf1 = new Intl.NumberFormat("es-ES", { useGrouping: "always", minimumFractionDigits: 1, maximumFractionDigits: 1 });
const nf2 = new Intl.NumberFormat("es-ES", { useGrouping: "always", minimumFractionDigits: 2, maximumFractionDigits: 2 });
const minus = (t) => t.replace("-", "−");
export const fmt = {
  int: (v) => (v == null ? "—" : nf0.format(v)),
  pct: (v, d = 1) => (v == null ? "—" : `${(d === 2 ? nf2 : d === 0 ? nf0 : nf1).format(v)} %`), // espacio duro: el % no salta de linea
  pp: (v) => (v == null ? "—" : `${v > 0 ? "+" : ""}${minus(nf1.format(v))} puntos`),
  num: (v, d = 1) => (v == null ? "—" : (d === 0 ? nf0 : d === 2 ? nf2 : nf1).format(v)),
  signed: (v) => (v == null ? "—" : `${v > 0 ? "+" : ""}${minus(nf0.format(v))}`),
  signed1: (v) => (v == null ? "—" : `${v > 0 ? "+" : ""}${minus(nf1.format(v))}`),
};

export function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

// Etiquetas de origen del dato: dos, claras. Las cotas exactas y la inferencia se presentan juntas como estimacion.
const EPI = {
  observed: ["epi-obs", "Dato oficial"],
  estimate: ["epi-est", "Estimación sobre datos reales"],
};
export function epi(...levels) {
  const keys = [...new Set(levels.map((l) => (l === "observed" ? "observed" : EPI[l] ? l : l ? "estimate" : null)).filter(Boolean))];
  return keys.map((k) => `<span class="epi ${EPI[k][0]}">${EPI[k][1]}</span>`).join(" ");
}
export function epiFrom(text) {
  const t = String(text || "");
  const out = [];
  if (t.includes("observed")) out.push("observed");
  if (t.includes("bounds_exact") || t.includes("ecological_inferred")) out.push("estimate");
  return epi(...out);
}

export function statusBadge(status) {
  if (!status) return `<span class="badge badge-na">sin datos</span>`;
  return status === "definitive"
    ? `<span class="badge badge-def">definitivo</span>`
    : `<span class="badge badge-prov">provisional</span>`;
}
export function unitLabel(u, plural = false) {
  const s = { cusec: ["barrio", "barrios"], cumun: ["municipio", "municipios"], prov_code: ["provincia", "provincias"], ccaa: ["comunidad", "comunidades"] }[u];
  return s ? s[plural ? 1 : 0] : u || "—";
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
  return `<div class="table-wrap" tabindex="0" role="group" aria-label="Tabla de datos"><table class="${cls}"><thead><tr>${headers.map((h) => `<th>${h}</th>`).join("")}</tr></thead>`
    + `<tbody>${rows.map((r) => `<tr>${r.map((c) => `<td>${c ?? "—"}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
}
// Tabla larga plegada: la pantalla respira y quien quiera las cifras las abre.
export function tableToggle(inner, label = "Ver tabla completa con cifras") {
  return `<details class="table-toggle"><summary>${label}</summary>${inner}</details>`;
}
// Detalle tecnico, siempre fuera de la vista principal.
export function howTo(html, label = "¿Cómo se calcula esto?") {
  return `<details class="how"><summary>${label}</summary><div class="how-body">${html}</div></details>`;
}

export function swatch(p) {
  return `<span class="sw" style="background:${color(p)}"></span>${esc(pname(p))}`;
}

export function deltaCell(v, unit = "pp") {
  if (v == null) return "—";
  const cls = v > 0 ? "up" : v < 0 ? "down" : "";
  return `<span class="${cls}">${unit === "pp" ? fmt.pp(v) : fmt.signed(v)}</span>`;
}
// Flecha de cambio: ▲ +19 en verde, ▼ -5 en rojo.
export function trend(v, unit = "") {
  if (v == null) return `<span class="trend flat">nuevo</span>`;
  if (Math.abs(v) < 1e-9) return `<span class="trend flat">= 0${unit}</span>`;
  const txt = unit === " puntos" ? fmt.signed1(v) : fmt.signed(v);
  return `<span class="trend ${v > 0 ? "up" : "down"}">${v > 0 ? "▲" : "▼"} ${txt}${unit}</span>`;
}

// Botones tipo pildora en vez de desplegables. items: [[valor, etiqueta, color?]].
// Marca una pildora como activa sin disparar su accion.
export function setPill(el, v) {
  document.getElementById(el)?.querySelectorAll("button").forEach((b) => {
    const on = b.dataset.v === String(v);
    b.setAttribute("aria-checked", String(on));
    b.tabIndex = on ? 0 : -1;
  });
}
export function pills(el, items, selected, onPick, aria = "") {
  const node = typeof el === "string" ? document.getElementById(el) : el;
  if (!node) return;
  node.classList.add("pills");
  node.setAttribute("role", "radiogroup");
  if (aria) node.setAttribute("aria-label", aria);
  const hasSel = items.some(([v]) => String(v) === String(selected));
  node.innerHTML = items.map(([v, l, c], i) => {
    const on = hasSel ? String(v) === String(selected) : i === 0;
    return `<button type="button" role="radio" data-v="${esc(v)}" aria-checked="${hasSel && on}" tabindex="${on ? 0 : -1}">`
      + `${c ? `<span class="dot" style="background:${c}"></span>` : ""}${esc(l)}</button>`;
  }).join("");
  const btns = [...node.querySelectorAll("button")];
  const pick = (b) => {
    btns.forEach((x) => { x.setAttribute("aria-checked", String(x === b)); x.tabIndex = x === b ? 0 : -1; });
    onPick(b.dataset.v);
  };
  btns.forEach((b) => { b.onclick = () => pick(b); });
  // Como un grupo de botones de radio: Tab entra y sale, las flechas cambian la opcion.
  node.onkeydown = (ev) => {
    const i = btns.indexOf(document.activeElement);
    const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[ev.key];
    if (i < 0 || (!step && ev.key !== "Home" && ev.key !== "End")) return;
    ev.preventDefault();
    const next = btns[ev.key === "Home" ? 0 : ev.key === "End" ? btns.length - 1 : (i + step + btns.length) % btns.length];
    next.focus();
    pick(next);
  };
}

// Hemiciclo de puntos con Plotly. seats: {clave: escanos}.
export function hemicycle(el, seats, { name = pname, col = color, height } = {}) {
  const keys = Object.keys(seats).filter((k) => seats[k] > 0).sort((a, b) => ideologyRank(a) - ideologyRank(b));
  const total = keys.reduce((a, k) => a + seats[k], 0);
  if (!total) return null;
  const rows = Math.max(4, Math.round(Math.sqrt(total / 2.6)));
  const radii = Array.from({ length: rows }, (_, i) => 1 + (i * 1.2) / rows);
  const sumR = radii.reduce((a, b) => a + b, 0);
  const per = radii.map((r) => Math.floor((total * r) / sumR));
  let rest = total - per.reduce((a, b) => a + b, 0);
  for (let i = rows - 1; rest > 0; i = (i - 1 + rows) % rows, rest--) per[i] += 1;
  const pts = [];
  radii.forEach((r, i) => {
    for (let j = 0; j < per[i]; j++) {
      const t = Math.PI * (1 - (per[i] === 1 ? 0.5 : j / (per[i] - 1)));
      pts.push([t, r * Math.cos(t), r * Math.sin(t)]);
    }
  });
  pts.sort((a, b) => b[0] - a[0]);
  const owner = keys.flatMap((k) => Array(seats[k]).fill(k));
  const node = typeof el === "string" ? document.getElementById(el) : el;
  if (!node) return null;
  // Hueco minimo entre dos escanos vecinos, en unidades del dibujo: entre filas o dentro de una fila.
  const gap = Math.min(1.2 / rows, ...radii.map((r, i) => (per[i] > 1 ? (Math.PI * r) / (per[i] - 1) : Infinity)));
  const dot = () => {
    const h = height || node.clientHeight || 330;
    return Math.max(3, Math.min(14, 0.8 * gap * Math.min((node.clientWidth || 500) / 4.6, h / 2.4)));
  };
  if (!node._hemiWatch) {
    node._hemiWatch = new ResizeObserver(() => {
      if (node._fullLayout && node._hemiDot) window.Plotly?.restyle(node, { "marker.size": node._hemiDot() });
    });
    node._hemiWatch.observe(node);
  }
  node._hemiDot = dot;
  const traces = keys.map((k) => {
    const idx = owner.map((o, i) => (o === k ? i : -1)).filter((i) => i >= 0);
    return { type: "scatter", mode: "markers", name: `${name(k)} ${seats[k]}`, x: idx.map((i) => pts[i][1]), y: idx.map((i) => pts[i][2]),
      marker: { color: col(k), size: dot(), line: { color: "#fff", width: 0.6 } },
      hovertemplate: `${esc(name(k))}: ${seats[k]} escaños<extra></extra>` };
  });
  return plot(node, traces, {
    xaxis: { visible: false, range: [-2.3, 2.3], fixedrange: true }, yaxis: { visible: false, range: [-0.1, 2.3], scaleanchor: "x", fixedrange: true },
    margin: { l: 0, r: 0, t: 0, b: 0 }, showlegend: false, ...(height ? { height } : {}),
    annotations: [{ x: 0, y: 0.25, text: `<b style="font-size:30px">${total}</b><br>escaños`, showarrow: false, font: { size: 14, color: "#52606d" } }],
  });
}

export const VAR_LABELS = {
  renta_neta_media_persona: "Renta por persona", delta_renta_5y_pct: "Cuánto ha subido la renta en 5 años",
  edad_media: "Edad media", pct_18_29: "Jóvenes de 18 a 29 años", pct_65_plus: "Mayores de 65 años",
  pct_extranjeros: "Población extranjera", delta_extranjeros_5y_pp: "Aumento de población extranjera en 5 años",
  pct_viviendas_alquiler: "Viviendas de alquiler", pct_viviendas_propiedad: "Viviendas en propiedad",
  pct_estudios_superiores: "Personas con estudios universitarios", tasa_paro_registrado: "Paro",
  pct_ingresos_pensiones: "Peso de las pensiones en los ingresos", pct_hogares_unipersonales: "Personas que viven solas",
  tamano_medio_hogar: "Tamaño medio del hogar", pct_autonomos_reta: "Autónomos",
  pct_afiliados_agrario: "Trabajadores del campo", densidad_hab_km2: "Densidad de población",
  gini: "Desigualdad de ingresos", log_densidad: "Densidad de población", dist_capital_km: "Distancia a la capital",
  precio_alquiler_m2: "Precio del alquiler", lat: "Estar más al norte", lon: "Estar más al este",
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
  if (v === "precio_alquiler_m2") return `${fmt.num(x)} €/m²`;
  return fmt.num(x, 2);
}

export function rgba(hex, a) {
  const h = String(hex || "#9e9e9e").replace("#", "");
  const n = parseInt(h.length === 3 ? h.split("").map((c) => c + c).join("") : h, 16);
  return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`;
}
// Texto oscuro o claro segun el color de fondo.
export function inkOn(hex) {
  const h = String(hex || "#9e9e9e").replace("#", "");
  const n = parseInt(h.length === 3 ? h.split("").map((c) => c + c).join("") : h, 16);
  const lum = 0.299 * ((n >> 16) & 255) + 0.587 * ((n >> 8) & 255) + 0.114 * (n & 255);
  return lum > 160 ? "#1f2933" : "#ffffff";
}

// Barras horizontales "antes (suave) frente a despues (solido)" con colores de partido.
// rows: [{party, a, b}] con a y b en %. names: etiquetas de las dos series.
export function compareBars(el, rows, names = ["2023", "2026"], { minPct = 0.5, unit = " %" } = {}) {
  const node = typeof el === "string" ? document.getElementById(el) : el;
  if (!node) return null;
  const list = rows.filter((r) => (r.a ?? 0) >= minPct || (r.b ?? 0) >= minPct)
    .sort((x, y) => (x.party === "OTROS") - (y.party === "OTROS") || (y.b ?? y.a ?? 0) - (x.b ?? x.a ?? 0));
  if (!list.length) return empty(node, "Sin datos para esta selección.");
  const y = list.map((r) => pname(r.party));
  const hasA = list.some((r) => r.a != null);
  const hasB = list.some((r) => r.b != null);
  const tr = (key, nm, solid) => ({
    type: "bar", orientation: "h", name: nm, y, x: list.map((r) => r[key] ?? null),
    marker: { color: list.map((r) => color(r.party)), opacity: solid ? 1 : 0.32 },
    text: solid ? list.map((r) => (r[key] != null ? `${fmt.num(r[key])}${unit}` : "")) : undefined,
    textposition: "outside", cliponaxis: false, hovertemplate: `%{y} · ${nm}: %{x:.1f}${unit}<extra></extra>`,
  });
  const traces = [hasA && tr("a", names[0], !hasB), hasB && tr("b", names[1], true)].filter(Boolean);
  node.style.height = `${Math.max(300, list.length * 44 + 60)}px`;
  return plot(node, traces, {
    barmode: "group", bargap: 0.28, bargroupgap: 0.06, showlegend: false,
    yaxis: { autorange: "reversed", automargin: true }, xaxis: { ticksuffix: unit, rangemode: "tozero" },
    margin: { l: 10, r: 64, t: 10, b: 40 },
  });
}

// Renderiza un grafico dentro de un <details> solo cuando se abre (Plotly necesita tamano visible).
export function onOpen(detailsId, render) {
  const d = document.getElementById(detailsId);
  if (!d) return;
  d.ontoggle = () => { if (d.open) render(); };
  if (d.open) render();
}
