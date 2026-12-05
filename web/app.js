// Arranque: solo descarga overview.json y manifest.json. Cada pestana carga su modulo y sus datos al abrirse.
import {
  E23, E26, ELECTIONS, LABEL, RELEASE_DL, RELEASE_URL, state, load, plot, fmt, esc, epi, statusBadge, unitLabel, notice,
  table, tableToggle, howTo, compareBars, swatch, deltaCell, trend, hemicycle, color, pname, isParty, ideologyRank,
} from "./common.js";

const TABS = {
  resumen: () => Promise.resolve({ init: initResumen }),
  perfiles: () => import("./profiles.js"),
  transferencias: () => import("./transfers.js"),
  mapa: () => import("./map.js"),
  socio: () => import("./socio.js"),
  simulador: () => import("./simulator.js"),
  datos: () => Promise.resolve({ init: initDatos }),
};
const started = new Set();
const SCOPE = { resident: "solo residentes en España", cera: "solo residentes en el extranjero", total: "residentes en España y en el extranjero" };

const SITE_TITLE = document.title;
let current = null;

// Avisa con un borde difuminado de que hay mas pestanas a un lado cuando no caben todas.
function tabsOverflow() {
  const nav = document.querySelector(".tabs");
  nav.classList.toggle("more-left", nav.scrollLeft > 4);
  nav.classList.toggle("more-right", nav.scrollLeft + nav.clientWidth < nav.scrollWidth - 4);
}

async function openTab(name) {
  if (!TABS[name]) name = "resumen";
  document.querySelectorAll(".tabs button").forEach((b) => {
    const on = b.dataset.tab === name;
    b.setAttribute("aria-selected", String(on));
    b.tabIndex = on ? 0 : -1;
    if (on) {
      document.title = name === "resumen" ? SITE_TITLE : `${b.textContent} · Observatorio Electoral de España`;
      b.scrollIntoView({ block: "nearest", inline: "nearest" });
    }
  });
  document.querySelectorAll(".panel").forEach((p) => { p.hidden = p.id !== `tab-${name}`; });
  if (location.hash.slice(1) !== name) history.replaceState(null, "", `#${name}`);
  // Al cambiar de pestana se empieza a leer desde arriba, no a media pagina.
  if (current && current !== name) {
    const top = document.querySelector("main").getBoundingClientRect().top + window.scrollY - document.querySelector(".masthead").offsetHeight;
    if (window.scrollY > top) window.scrollTo(0, Math.max(0, top));
  }
  current = name;
  tabsOverflow();
  if (started.has(name)) {
    window.dispatchEvent(new Event("resize")); // Plotly y Leaflet recalculan tamano al volver a ser visibles
    return;
  }
  started.add(name);
  const panel = document.getElementById(`tab-${name}`);
  try {
    const mod = await TABS[name]();
    await mod.init();
  } catch (err) {
    panel.insertAdjacentHTML("afterbegin", notice(`No se pudo cargar esta sección: ${esc(err.message)}`, "warn"));
  }
}

function renderStatus() {
  const m = state.manifest;
  const o = state.overview;
  const pills = ELECTIONS.map((e) => {
    const st = m?.data_status?.[e] ?? o?.elections?.[e]?.data_status;
    const cls = !st ? "na" : st === "definitive" ? "def" : "prov";
    const txt = !st ? "sin datos" : st === "definitive" ? "definitivo" : "provisional";
    return `<span class="status-pill ${cls}" title="${st === "provisional" ? "Escrutinio provisional: la web se actualiza sola con el definitivo" : ""}"><span class="dot"></span>${LABEL[e]} · ${txt}</span>`;
  }).join("");
  const gen = m?.generated_at ? new Date(m.generated_at).toLocaleString("es-ES", { dateStyle: "medium", timeStyle: "short" }) : null;
  document.getElementById("status-box").innerHTML = pills + (gen ? `<span class="updated">Actualizado ${gen}</span>` : "");
  if (gen) document.getElementById("footer-generated").textContent = `Datos generados el ${gen}.`;
}

// ---------------------------------------------------------------- Resumen
let simPromise = null;
// simulator_base.json solo se pide cuando el navegador esta libre, para no competir con la carga inicial.
function idleSim() {
  if (!simPromise) {
    simPromise = new Promise((r) => (window.requestIdleCallback ? requestIdleCallback(r, { timeout: 2500 }) : setTimeout(r, 1200)))
      .then(() => load("simulator_base.json"));
  }
  return simPromise;
}

function kpi(label, value, sub = "") {
  return `<div class="kpi"><div class="label">${label}</div><div class="value">${value}</div><div class="sub">${sub}</div></div>`;
}
function headline(kicker, main, sub, c) {
  return `<article class="headline" style="--hc:${c}"><div class="hl-kicker">${kicker}</div><div class="hl-main">${main}</div><div class="hl-sub">${sub}</div></article>`;
}

function comparisonRows(o, a, b) {
  if (o.comparison?.length) return o.comparison;
  const last = b || a;
  const y = b ? "2026" : "2023";
  return (last.parties || []).map((p) => ({ party: p.party, [`pct_${y}`]: p.pct_validos, [`escanos_${y}`]: p.escanos, [`votos_${y}`]: p.votos }));
}

function renderCards(comp, seats26, seats23, computed) {
  const isNew = (r) => !(r.pct_2023 > 0) && (r.pct_2026 ?? 0) >= 1;
  const rows = comp.filter((r) => isParty(r.party) && ((seats26[r.party] || 0) > 0 || (r.pct_2026 ?? r.pct_2023 ?? 0) >= 1 || isNew(r)))
    .sort((x, y) => (seats26[y.party] || 0) - (seats26[x.party] || 0) || (y.pct_2026 ?? y.pct_2023 ?? 0) - (x.pct_2026 ?? x.pct_2023 ?? 0))
    .slice(0, 8);
  const hasSeats = Object.values(seats26).some((v) => v > 0);
  document.getElementById("party-cards").innerHTML = rows.map((r) => {
    const s = seats26[r.party] || 0;
    const prev = seats23[r.party];
    const big = hasSeats ? `${s}<small>escaños</small>` : `${fmt.pct(r.pct_2026 ?? r.pct_2023)}`;
    const seatTrend = hasSeats && !isNew(r) ? trend(s - (prev || 0)) : "";
    return `<article class="party-card${isNew(r) ? " new-force" : ""}" style="--pc:${color(r.party)}">
      <div class="pc-name"><span class="sw" style="background:${color(r.party)};margin:0"></span>${esc(pname(r.party))}${isNew(r) ? '<span class="tag-new">nuevo</span>' : ""}</div>
      <div class="pc-seats">${big}</div>
      <div class="pc-line">${seatTrend}${hasSeats ? `<span>${fmt.pct(r.pct_2026 ?? r.pct_2023)} de los votos</span>` : ""}${r.delta_pp != null ? `<span>${trend(r.delta_pp, " puntos")}</span>` : ""}</div>
    </article>`;
  }).join("") + (computed && hasSeats ? `<p class="footnote" style="grid-column:1/-1">Escaños calculados aplicando la ley electoral al escrutinio provisional.</p>` : "");
}

function renderHeadlines(o, comp, a, b) {
  const both = comp.filter((r) => isParty(r.party) && r.delta_pp != null && r.pct_2023 > 0 && r.pct_2026 != null);
  const cards = [];
  const winner = [...comp].filter((r) => isParty(r.party)).sort((x, y) => (y.pct_2026 ?? 0) - (x.pct_2026 ?? 0))[0];
  if (b && winner?.pct_2026 != null) cards.push(headline("Quién gana", esc(pname(winner.party)), `Primera fuerza con el ${fmt.pct(winner.pct_2026)} de los votos`, color(winner.party)));
  if (both.length) {
    const up = both.reduce((m, r) => (r.delta_pp > m.delta_pp ? r : m));
    const down = both.reduce((m, r) => (r.delta_pp < m.delta_pp ? r : m));
    if (up.delta_pp > 0) cards.push(headline("Quién más sube", esc(pname(up.party)), `${trend(up.delta_pp, " puntos")} · del ${fmt.pct(up.pct_2023)} al ${fmt.pct(up.pct_2026)}`, color(up.party)));
    if (down.delta_pp < 0) cards.push(headline("Quién más baja", esc(pname(down.party)), `${trend(down.delta_pp, " puntos")} · del ${fmt.pct(down.pct_2023)} al ${fmt.pct(down.pct_2026)}`, color(down.party)));
  }
  const last = b || a;
  if (last?.participacion_pct != null) {
    cards.push(headline("Participación", fmt.pct(last.participacion_pct),
      a && b && o.participacion_delta_pp != null
        ? (o.participacion_2023_comparable_pct != null
          ? `${trend(o.participacion_delta_pp, " puntos")} respecto a 2023 (${fmt.pct(o.participacion_2023_comparable_pct)}, solo residentes)`
          : `${trend(o.participacion_delta_pp, " puntos")} respecto a 2023 (${fmt.pct(a.participacion_pct)})`)
        : `Votaron ${fmt.int(last.votantes)} personas`, "#455a64"));
  }
  const fresh = comp.filter((r) => isParty(r.party) && !(r.pct_2023 > 0) && (r.pct_2026 ?? 0) >= 1).sort((x, y) => y.pct_2026 - x.pct_2026)[0];
  if (fresh) cards.push(headline(`Nueva fuerza: ${esc(pname(fresh.party))}`, fmt.pct(fresh.pct_2026), `de los votos en su primera elección general${fresh.escanos_2026 ? ` · ${fresh.escanos_2026} escaños` : ""}`, color(fresh.party)));
  document.getElementById("headlines").innerHTML = cards.join("");
}

// Frase de portada: quien gana, con cuantos escanos y a cuanto queda de la mayoria absoluta.
const ARTICLE = new Set(["PP", "PSOE", "PNV", "BNG"]);
function renderLead(seats, seats23, last, o, b) {
  const node = document.getElementById("lead");
  const top = Object.entries(seats).filter(([k]) => isParty(k)).sort((x, y) => y[1] - x[1]);
  if (!top.length || !top[0][1]) return;
  const [k, n] = top[0];
  const tie = top[1] && top[1][1] === n;
  const prev = seats23[k];
  const d = prev != null ? n - prev : null;
  const who = `${ARTICLE.has(k) ? "El " : ""}${esc(pname(k))}`;
  const change = d == null || !b ? "" : d === 0 ? ", los mismos que en 2023" : `, ${Math.abs(d)} ${d > 0 ? "más" : "menos"} que en 2023`;
  const maj = n >= 176 ? "Tiene mayoría absoluta." : `Le faltan ${176 - n} para la mayoría absoluta.`;
  const part = last?.participacion_pct == null ? "" : `Votó el ${fmt.pct(last.participacion_pct)} del censo`
    + (b && o.participacion_delta_pp != null ? `, ${fmt.num(Math.abs(o.participacion_delta_pp))} puntos ${o.participacion_delta_pp >= 0 ? "más" : "menos"} que en 2023.` : ".");
  node.innerHTML = (tie ? `${who} empata en cabeza con ${n} escaños.` : `${who} gana las elecciones con ${n} escaños${change}. ${maj}`)
    + (part ? `<span class="lead-sub">${part}${b?.data_status === "provisional" ? " Son datos del escrutinio provisional." : ""}</span>` : "");
  node.hidden = false;
}

// Barra de escanos de izquierda a derecha con la marca de la mayoria absoluta.
function renderSeatStrip(seats) {
  const keys = Object.keys(seats).filter((k) => seats[k] > 0).sort((x, y) => ideologyRank(x) - ideologyRank(y));
  const total = keys.reduce((t, k) => t + seats[k], 0);
  if (!total) return;
  document.getElementById("seat-strip").innerHTML = `<div class="seat-strip" aria-hidden="true">
    <div class="bar">${keys.map((k) => `<div style="flex:${seats[k]} 0 0;background:${color(k)}" title="${esc(pname(k))}: ${seats[k]} escaños"></div>`).join("")}<div class="mark" style="left:${(100 * 176) / total}%"></div></div>
    <div class="cap"><span style="left:${(100 * 176) / total}%">176 · mayoría absoluta</span></div></div>`;
}

function renderVoteChart(comp, a, b) {
  compareBars("chart-votos", comp.map((r) => ({ party: r.party, a: a ? r.pct_2023 : null, b: b ? r.pct_2026 : null })));
}

function initResumen() {
  const o = state.overview;
  document.getElementById("resumen-epi").innerHTML = epi("observed");
  const el = o?.elections || {};
  const a = el[E23];
  const b = el[E26];
  if (!a && !b) {
    document.querySelector("#tab-resumen .hero").outerHTML = notice("Todavía no hay resultados publicados.", "empty");
    return;
  }
  const last = b || a;
  const lastE = b ? E26 : E23;
  const comp = comparisonRows(o, a, b);
  const seatsOf = (e) => Object.fromEntries((el[e]?.parties || []).filter((p) => p.escanos != null).map((p) => [p.party, p.escanos]));
  const seats23 = seatsOf(E23);
  let seatsLast = seatsOf(lastE);
  const hasSeats = Object.values(seatsLast).some((v) => v > 0);
  document.getElementById("hemi-title").textContent = `Así queda el Congreso · ${LABEL[lastE]}`;
  renderCards(comp, seatsLast, b ? seats23 : {}, false);
  if (hasSeats) {
    hemicycle("hemi", seatsLast);
    renderSeatStrip(seatsLast);
    renderLead(seatsLast, b ? seats23 : {}, last, o, b);
    document.getElementById("hemi-note").textContent = `Cada punto es un escaño, de izquierda a derecha${b?.data_status === "provisional" ? " · escrutinio provisional" : ""}`;
  } else {
    document.getElementById("hemi").innerHTML = notice("Calculando el reparto de escaños…", "empty");
    idleSim().then((sim) => {
      const nat = sim?.elections?.[lastE]?.national?.seats;
      if (!nat || !Object.keys(nat).length) {
        document.getElementById("hemi").innerHTML = notice("El reparto de escaños aún no está disponible.", "empty");
        return;
      }
      seatsLast = nat;
      hemicycle("hemi", nat);
      renderSeatStrip(nat);
      renderLead(nat, b ? seats23 : {}, last, o, b);
      document.getElementById("hemi-note").textContent = "Reparto calculado aplicando la ley electoral al escrutinio provisional · mayoría absoluta en 176";
      renderCards(comp, nat, b ? seats23 : {}, true);
    });
  }
  renderHeadlines(o, comp, a, b);
  renderVoteChart(comp, a, b);

  const rows = [...comp].sort((x, y) => (y.pct_2026 ?? y.pct_2023 ?? 0) - (x.pct_2026 ?? x.pct_2023 ?? 0)).map((r) => [swatch(r.party),
    fmt.int(r.votos_2023), fmt.pct(r.pct_2023, 2), r.escanos_2023 ?? "—", fmt.int(r.votos_2026), fmt.pct(r.pct_2026, 2), r.escanos_2026 ?? "—",
    deltaCell(r.delta_pp), r.escanos_2023 != null || r.escanos_2026 != null ? deltaCell((r.escanos_2026 ?? 0) - (r.escanos_2023 ?? 0), "n") : "—"]);
  document.getElementById("tabla-comparativa").innerHTML = tableToggle(table(
    ["Partido", "Votos 2023", "% 2023", "Escaños 2023", "Votos 2026", "% 2026", "Escaños 2026", "Cambio en %", "Cambio en escaños"], rows));

  const abst = (x) => (x ? x.censo - x.votantes : null);
  const vs = (k, f) => (a && b && a[k] != null ? `En 2023: ${f(a[k])}` : "");
  document.getElementById("kpis").innerHTML = [
    kpi("Votantes", fmt.int(last.votantes), vs("votantes", fmt.int)),
    kpi("Se quedaron en casa", fmt.int(abst(last)), last.participacion_pct != null ? `${fmt.pct(100 - last.participacion_pct)} del censo` : ""),
    kpi("Con derecho a voto", fmt.int(last.censo), SCOPE[last.vote_scope] ? `Cuenta ${SCOPE[last.vote_scope]}` : ""),
    kpi("Votos en blanco", fmt.int(last.blancos), `${fmt.pct(last.blancos_pct)} de los votos válidos`),
    kpi("Votos nulos", fmt.int(last.nulos), `${fmt.pct(last.nulos_pct)} de los votantes`),
    `<div class="kpi" id="kpi-senado"><div class="label">Senado</div><div class="value">—</div><div class="sub">senadores elegidos en las urnas</div></div>`,
  ].join("");
  idleSim().then((sim) => {
    const node = document.getElementById("kpi-senado");
    const v = sim?.elections?.[lastE]?.senado?.seats_total;
    if (!node) return;
    if (!v) {
      node.querySelector(".sub").textContent = "sin datos del Senado todavía";
      return;
    }
    node.querySelector(".value").textContent = v;
    const s = sim.elections[lastE].senado.seats || {};
    const top = Object.entries(s).filter(([, n]) => n > 0).sort((x, y) => y[1] - x[1] || ideologyRank(x[0]) - ideologyRank(y[0])).slice(0, 3);
    node.querySelector(".sub").textContent = top.length ? top.map(([k, n]) => `${pname(k)} ${n}`).join(" · ") : "senadores elegidos en las urnas";
  });
}

// ---------------------------------------------------------------- Datos y fuentes
const RELEASE_FILES = [
  ["Resultados electorales", ["results_seccion.parquet", "results_municipio.parquet", "results_provincia.parquet", "results_mesa.parquet", "party_mapping.parquet", "manifest_electoral.json"]],
  ["Datos de población, renta y empleo", ["ine_renta_cusec.parquet", "ine_demografia_cusec.parquet", "empleo_vivienda_mun.parquet", "manifest_socioeconomic.json"]],
  ["Mapas", ["geo_features_cusec.parquet", "provincias.geojson", "municipios.geojson", "web_geo_secciones.tar.gz", "manifest_geo.json"]],
  ["Análisis", ["duncan_davis_bounds.parquet", "ecological_profiles.parquet", "vote_transfers_2023_2026.parquet", "extreme_sections.parquet",
    "multivariable_shap.parquet", "socioeconomic_deciles.parquet", "ecological_profiles_stratified.parquet", "micro_archetypes.parquet",
    "micro_archetypes_units.parquet", "split_ticket.parquet", "mesa_anomalies.parquet", "manifest_analysis.json", "manifest_site.json"]],
];
const METHOD_LABELS = {
  duncan_davis: "Rango seguro (cotas de Duncan–Davis)", rxc: "Estimación con datos reales (inferencia ecológica RxC)", extremes: "Barrios extremos",
  shap: "Factores del voto (SHAP y regresión WLS)", stratified: "Estimación por zonas", archetypes: "Tipos de barrios (micro-arquetipos)",
  mesas: "Mesas con resultados inusuales", split_ticket: "Voto distinto en Congreso y Senado", categorias_censo: "Categorías sobre el censo",
};
// Los textos del backend son tecnicos: se traducen a palabras llanas para la vista principal.
const PLAIN = [[/las estimaciones RxC/gi, "las estimaciones"], [/\bel RxC\b/g, "la estimación"], [/\bRxC\b/g, "estimación"],
  [/(^|[.!?]\s+)?(solo|sólo) las cotas (de )?Duncan[–-]Davis son/gi, (m, p) => (p != null ? `${p}Solo` : "solo") + " el rango seguro es"],
  [/(las |solo las )?cotas (de )?Duncan[–-]Davis/gi, (m) => (/^solo/i.test(m) ? "solo el rango seguro" : "el rango seguro")], [/Duncan[–-]Davis/g, "rango seguro"],
  [/(^|[.!?]\s+)?las cotas son/gi, (m, p) => (p != null ? `${p}El` : "el") + " rango seguro es"], [/las cotas/gi, "el rango seguro"], [/el IC bootstrap/gi, "el margen de error"], [/\bIC\b/g, "margen de error"], [/\bbootstrap\b/gi, "remuestreo"],
  [/\bcusec\b/g, "barrio"], [/\bcumun\b/g, "municipio"], [/\bWLS\b/g, "regresión"], [/\bSHAP\b/g, "importancia"],
  [/Inferencia ecol[oó]gica:/gi, "Estimaciones:"], [/data_status='provisional'/g, "el escrutinio sea provisional"], [/->/g, " a "],
  [/el pipeline se re-ejecuta/gi, "la web se recalcula sola"], [/(\d) pp\b/g, "$1 puntos"], [/\bCERA\b/g, "a los residentes en el extranjero"],
  [/0 encuestas, 0 CIS:/g, "Sin encuestas ni CIS:"], [/grupo X/g, "cada grupo"], [/poblaci[oó]n INE/g, "la población del INE"]];
const plain = (t) => PLAIN.reduce((s, [re, to]) => s.replace(re, to), String(t ?? ""));
const VAR_PLAIN = { religion: "Religión", ideologia_declarada: "Ideología", sexo: "Voto por sexo", voto_individual_de_extranjeros: "Voto de los extranjeros",
  nuevos_votantes_y_fallecidos: "Nuevos votantes y fallecidos" };
const varPlain = (v) => VAR_PLAIN[v] || String(v).replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
const ANALYSIS_NAMES = { profiles: "Quién vota a quién", transfers: "De dónde vienen los votos", common: "Barrios extremos, factores y tipos de barrios" };

function coverage(g) {
  if (!g) return ["—", "—", "no disponible"];
  const cov = Object.entries(g.coverage_censo || {}).map(([e, v]) => `${LABEL[e] || e}: ${fmt.pct(v * 100, 0)}`).join(" · ");
  return [g.n_units ? `${fmt.int(g.n_units)} ${unitLabel(g.unit, true)}` : unitLabel(g.unit, true), cov || "—", (g.fallback_reasons || []).length ? "con limitaciones" : "completo"];
}

function initDatos() {
  const m = state.manifest;
  const root = document.getElementById("datos-root");
  if (!m) {
    root.innerHTML = notice("Los datos todavía no se han publicado.", "empty");
    return;
  }
  const g = m.granularity || {};
  const covRows = [
    ...ELECTIONS.map((e) => [`${ANALYSIS_NAMES.profiles} · ${LABEL[e]}`, ...coverage(g.profiles?.[e])]),
    [ANALYSIS_NAMES.transfers, ...coverage(g.transfers)],
    [ANALYSIS_NAMES.common, ...coverage(g.common)],
  ];
  const terr = m.territorial || {};
  const terrRow = (k, label) => {
    const t = terr[k];
    if (!t) return [label, "—"];
    return [label, t.available ? `disponible${t.n_secciones ? ` · ${fmt.int(t.n_secciones)} barrios` : ""}${t.n_mesas ? ` · ${fmt.int(t.n_mesas)} mesas` : ""}`
      : `todavía no disponible`];
  };
  const links = RELEASE_FILES.map(([grp, files]) => `<h3 style="margin-top:12px">${grp}</h3><div class="dl-list">${files.map((f) => `<a href="${RELEASE_DL}${f}" rel="noopener">${f}</a>`).join("")}</div>`).join("");
  const outputs = Object.entries(m.outputs || {}).map(([k, v]) => [esc(k), `${fmt.num(v.bytes / 1024, 0)} KB`]);
  const lazy = Object.entries(m.lazy_outputs || {}).map(([k, v]) => [esc(k), `${v.files} ficheros · ${fmt.num(v.bytes / 1048576, 1)} MB`]);
  const granRaw = [
    ...ELECTIONS.map((e) => [`Perfiles ${LABEL[e]}`, g.profiles?.[e]]), ["Transferencias", g.transfers], ["Comunes", g.common],
  ].map(([n, x]) => [esc(n), esc(x?.unit || "—"), fmt.int(x?.n_units), esc((x?.fallback_reasons || []).join("; ")) || "—"]);
  const status = ELECTIONS.map((e) => {
    const st = m.data_status?.[e];
    return `<li><strong>${LABEL[e]}</strong> ${statusBadge(st)} ${st === "provisional" ? "Escrutinio provisional de la noche electoral. La web se actualizará sola cuando salga el definitivo." : st ? "Escrutinio oficial definitivo." : "Todavía sin datos."}</li>`;
  }).join("");
  root.innerHTML = `
    <div class="grid-2">
      <article class="card"><h3>Qué es oficial y qué es estimación</h3>
        <p style="margin:10px 0 6px">${epi("observed")}</p>
        <p class="subtitle">Resultados tal cual los publica el Ministerio del Interior, y datos de población del INE.</p>
        <p style="margin:14px 0 6px">${epi("estimate")}</p>
        <p class="subtitle">Cálculos hechos sobre esos datos reales para saber cómo vota cada grupo o cómo se movieron los votos. No usamos encuestas. Siempre damos un rango seguro: los valores mínimo y máximo que son matemáticamente posibles.</p>
      </article>
      <article class="card"><h3>Estado de los datos</h3><ul class="clean">${status}</ul>
        ${(m.missing_inputs || []).length ? notice("Faltan algunas fuentes por publicar; las secciones afectadas lo indican.", "warn") : ""}
      </article>
    </div>
    <div class="grid-2">
      <article class="card"><h3>Lo que no se puede saber sin encuestas</h3>
        <p class="subtitle">Hay preguntas que los datos públicos no permiten responder. No las inventamos.</p>
        ${table(["Qué", "Por qué no"], (m.not_identifiable || []).map((r) => [esc(varPlain(r.variable)), `<span style="white-space:normal">${esc(plain(r.motivo))}</span>`]), "left")}</article>
      <article class="card"><h3>Límites que conviene conocer</h3><ul class="clean">${(m.limitations || []).map((l) => `<li>${esc(plain(l))}</li>`).join("") || "<li>Sin límites declarados.</li>"}</ul></article>
    </div>
    <article class="card"><h3>Hasta dónde llega el detalle</h3>
      <p class="subtitle">Cuanto más pequeña es la zona, más fino es el análisis. Cuando faltan datos de barrio, usamos municipios.</p>
      ${table(["Análisis", "Zonas usadas", "Parte del censo cubierta", "Estado"], covRows)}
      ${table(["Datos del mapa y de mesas", "Estado"], [terrRow("secciones_data", "Resultados barrio a barrio"), terrRow("mesas", "Resultados mesa a mesa"), terrRow("split_ticket", "Congreso frente a Senado")], "left")}
    </article>
    <article class="card"><h3>Fuentes oficiales</h3><ul class="clean">
      <li>Ministerio del Interior: resultados por mesa, barrio, municipio y provincia. El 29N 2026, con la difusión oficial de la noche electoral.</li>
      <li>INE: renta de los hogares, padrón, censo de población y viviendas, y mapa de barrios (secciones censales).</li>
      <li>SEPE: paro registrado por municipio. Seguridad Social: afiliados por tipo de trabajo.</li>
      <li>Ministerio de Vivienda: precios de vivienda y alquiler.</li>
    </ul></article>
    <article class="card"><h3>Descarga todos los datos</h3>
      <p class="subtitle">Ficheros abiertos en <a href="${RELEASE_URL}" rel="noopener">GitHub</a>, en formato Parquet: se abren con Python, R o DuckDB.</p>${links}</article>
    ${howTo(`
      <dl class="method">${Object.entries(m.methodology || {}).map(([k, v]) => `<dt>${esc(METHOD_LABELS[k] || k)}</dt><dd>${esc(v)}</dd>`).join("")}</dl>
      <p style="margin-top:14px">Estado del proceso: <strong>${esc(m.status || "—")}</strong> · generado ${esc(m.generated_at || "—")} · ${esc(m.n_boot ?? "—")} réplicas bootstrap para los márgenes de error.</p>
      ${(m.missing_inputs || []).length ? `<p>Insumos ausentes: ${m.missing_inputs.map(esc).join(", ")}</p>` : ""}
      ${(m.warnings || []).length ? `<p>Avisos: ${m.warnings.map(esc).join(" · ")}</p>` : ""}
      ${m.errors && Object.keys(m.errors).length ? `<p>Módulos con error en la última ejecución: ${Object.keys(m.errors).map(esc).join(", ")}</p>` : ""}
      ${table(["Análisis", "Unidad", "Unidades", "Motivo de degradación"], granRaw, "left")}
      ${table(["Fichero de la web", "Tamaño"], outputs, "left")}
      ${lazy.length ? table(["Carpeta por provincia", "Volumen"], lazy, "left") : ""}`, "Detalle técnico: métodos, ficheros y estado del proceso")}`;
}

async function main() {
  document.querySelector(".tabs").addEventListener("click", (ev) => {
    const btn = ev.target.closest("button[data-tab]");
    if (btn) openTab(btn.dataset.tab);
  });
  document.querySelector(".tabs").addEventListener("scroll", tabsOverflow, { passive: true });
  window.addEventListener("resize", tabsOverflow);
  document.querySelector(".tabs").addEventListener("keydown", (ev) => {
    if (!["ArrowRight", "ArrowLeft", "Home", "End"].includes(ev.key)) return;
    const btns = [...document.querySelectorAll(".tabs button")];
    const i = btns.indexOf(document.activeElement);
    if (i < 0) return;
    ev.preventDefault();
    const next = ev.key === "Home" ? btns[0] : ev.key === "End" ? btns[btns.length - 1]
      : btns[(i + (ev.key === "ArrowRight" ? 1 : btns.length - 1)) % btns.length];
    next.focus();
    openTab(next.dataset.tab);
  });
  window.addEventListener("hashchange", () => openTab(location.hash.slice(1)));
  const [overview, manifest] = await Promise.all([load("overview.json"), load("manifest.json")]);
  state.overview = overview;
  state.manifest = manifest;
  state.partyInfo = overview?.party_info || {};
  renderStatus();
  if (!overview) {
    document.getElementById("resumen-alert").innerHTML = notice("Los datos todavía no se han publicado. Aparecerán aquí en cuanto estén listos.", "warn");
  }
  openTab(location.hash.slice(1) || "resumen");
}

main();
