// Arranque: solo descarga overview.json y manifest.json. Cada pestana carga su modulo y sus datos al abrirse.
import {
  E23, E26, ELECTIONS, LABEL, RELEASE_DL, RELEASE_URL, state, load, plot, fmt, esc, epi, statusBadge,
  unitLabel, notice, table, swatch, deltaCell, color, pname,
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
const SCOPE = { resident: "solo residentes en España (sin CERA)", cera: "solo residentes en el extranjero (CERA)", total: "residentes + CERA" };

async function openTab(name) {
  if (!TABS[name]) name = "resumen";
  document.querySelectorAll(".tabs button").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.tab === name)));
  document.querySelectorAll(".panel").forEach((p) => { p.hidden = p.id !== `tab-${name}`; });
  if (location.hash.slice(1) !== name) history.replaceState(null, "", `#${name}`);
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
  const box = document.getElementById("status-box");
  const rows = ELECTIONS.map((e) => {
    const st = m?.data_status?.[e] ?? o?.elections?.[e]?.data_status;
    const unit = m?.granularity?.profiles?.[e]?.unit;
    return `<div class="row"><strong>${LABEL[e]}</strong><span>${statusBadge(st)}${unit ? ` · ${unitLabel(unit)}` : ""}</span></div>`;
  }).join("");
  const gen = m?.generated_at ? new Date(m.generated_at).toLocaleString("es-ES", { dateStyle: "medium", timeStyle: "short" }) : null;
  box.innerHTML = `${rows}${gen ? `<div class="row"><span>Actualizado</span><span>${gen}</span></div>` : ""}`;
  if (gen) document.getElementById("footer-generated").textContent = `Datos generados el ${gen}.`;
}

// ---------------------------------------------------------------- Resumen
function kpi(label, value, sub = "", lead = false) {
  return `<div class="kpi${lead ? " lead" : ""}"><div class="label">${label}</div><div class="value">${value}</div><div class="sub">${sub}</div></div>`;
}

function initResumen() {
  const o = state.overview;
  document.getElementById("resumen-epi").innerHTML = epi("observed");
  const el = o?.elections || {};
  const a = el[E23];
  const b = el[E26];
  if (!a && !b) {
    document.getElementById("kpis").outerHTML = notice("Todavía no hay resultados publicados en <code>overview.json</code>.", "empty");
    return;
  }
  const last = b || a;
  const lastE = b ? E26 : E23;
  const diff = (k) => (a && b && a[k] != null && b[k] != null ? b[k] - a[k] : null);
  const abst = (x) => (x ? x.censo - x.votantes : null);
  const abstPct = (x) => (x?.participacion_pct != null ? 100 - x.participacion_pct : null);
  const prev = (x, f) => (a && b ? `23J: ${f(x)}` : "");
  const cards = [
    kpi(`Participación ${LABEL[lastE]}`, fmt.pct(last.participacion_pct, 2),
      a && b ? `${deltaCell(o.participacion_delta_pp)} frente a 23J (${fmt.pct(a.participacion_pct, 2)})` : "", true),
    kpi("Votantes", fmt.int(last.votantes), `${prev(a, (x) => fmt.int(x.votantes))}${diff("votantes") != null ? ` · ${deltaCell(diff("votantes"), "n")}` : ""}`),
    kpi("Abstención", fmt.int(abst(last)), `${fmt.pct(abstPct(last), 2)} del censo${a && b ? ` · 23J ${fmt.pct(abstPct(a), 2)}` : ""}`),
    kpi("Censo", fmt.int(last.censo), prev(a, (x) => fmt.int(x.censo))),
    kpi("Votos en blanco", fmt.int(last.blancos), `${fmt.pct(last.blancos_pct, 2)} de válidos${a && b ? ` · 23J ${fmt.pct(a.blancos_pct, 2)}` : ""}`),
    kpi("Votos nulos", fmt.int(last.nulos), `${fmt.pct(last.nulos_pct, 2)} de votantes${a && b ? ` · 23J ${fmt.pct(a.nulos_pct, 2)}` : ""}`),
    kpi("Congreso", last.escanos_total ? fmt.int(last.escanos_total) : "—",
      last.escanos_total ? "escaños; mayoría absoluta 176" : "escaños aún sin asignar en los datos publicados"),
    `<div class="kpi" id="kpi-senado"><div class="label">Senado</div><div class="value">—</div><div class="sub">escaños de elección directa</div></div>`,
  ];
  const status = ELECTIONS.filter((e) => el[e]).map((e) => `${LABEL[e]} ${statusBadge(el[e].data_status)}`).join(" · ");
  document.getElementById("kpis").innerHTML = cards.join("");
  document.getElementById("kpis").insertAdjacentHTML("beforebegin",
    `<p class="hint">${status}. Ámbito de voto: ${esc(SCOPE[last.vote_scope] || last.vote_scope || "sin dato")}.</p>`);
  if (b?.data_status === "provisional") {
    document.getElementById("kpis").insertAdjacentHTML("beforebegin",
      notice("Los resultados del 29N 2026 son <strong>provisionales</strong>. La web se actualiza sola cuando se publiquen los definitivos.", "warn"));
  }
  fillSenado();

  const comp = o.comparison?.length ? o.comparison
    : (last.parties || []).map((p) => ({ party: p.party, [`pct_${lastE.slice(0, 4)}`]: p.pct_validos, [`escanos_${lastE.slice(0, 4)}`]: p.escanos, [`votos_${lastE.slice(0, 4)}`]: p.votos }));
  const top = comp.filter((r) => (r.pct_2026 ?? 0) >= 0.5 || (r.pct_2023 ?? 0) >= 0.5 || r.escanos_2026 || r.escanos_2023);
  const parties = top.map((r) => r.party);
  const trace = (yr, key, opacity) => ({
    type: "bar", name: yr === "2023" ? "23J 2023" : "29N 2026", x: parties.map(pname), y: top.map((r) => r[`${key}_${yr}`]),
    marker: { color: parties.map(color), opacity, line: { color: parties.map(color), width: 1.5 } },
    hovertemplate: `%{x}<br>${yr}: %{y}${key === "pct" ? " %" : " escaños"}<extra></extra>`,
  });
  const years = [a && "2023", b && "2026"].filter(Boolean);
  plot("chart-votos", years.map((y) => trace(y, "pct", y === "2023" ? 0.4 : 1)), { barmode: "group", yaxis: { title: "% válidos", ticksuffix: " %" } });
  const seatParties = top.filter((r) => r.escanos_2023 || r.escanos_2026);
  plot("chart-escanos", years.map((y) => ({
    ...trace(y, "escanos", y === "2023" ? 0.4 : 1),
    x: seatParties.map((r) => pname(r.party)), y: seatParties.map((r) => r[`escanos_${y}`] ?? 0),
    marker: { color: seatParties.map((r) => color(r.party)), opacity: y === "2023" ? 0.4 : 1 },
    text: seatParties.map((r) => r[`escanos_${y}`] ?? 0), textposition: "outside",
  })), { barmode: "group", yaxis: { title: "escaños" } });

  const rows = comp.map((r) => [swatch(r.party), fmt.int(r.votos_2023), fmt.pct(r.pct_2023, 2), r.escanos_2023 ?? "—",
    fmt.int(r.votos_2026), fmt.pct(r.pct_2026, 2), r.escanos_2026 ?? "—", deltaCell(r.delta_pp),
    r.escanos_2023 != null || r.escanos_2026 != null ? deltaCell((r.escanos_2026 ?? 0) - (r.escanos_2023 ?? 0), "n") : "—"]);
  document.getElementById("tabla-comparativa").innerHTML = table(
    ["Partido", "Votos 2023", "% 2023", "Esc. 2023", "Votos 2026", "% 2026", "Esc. 2026", "Δ % válidos", "Δ escaños"], rows);
}

async function fillSenado() {
  // Se pide cuando el navegador esta libre, para no competir con la carga inicial.
  await new Promise((r) => (window.requestIdleCallback ? requestIdleCallback(r, { timeout: 2500 }) : setTimeout(r, 1200)));
  const sim = await load("simulator_base.json");
  const node = document.getElementById("kpi-senado");
  if (!node) return;
  const parts = ELECTIONS.map((e) => [e, sim?.elections?.[e]?.senado?.seats_total]).filter(([, v]) => v);
  if (!parts.length) {
    node.querySelector(".sub").textContent = "sin datos del Senado todavía";
    return;
  }
  node.querySelector(".value").textContent = parts[parts.length - 1][1];
  node.querySelector(".sub").textContent = `escaños electos · ${parts.map(([e, v]) => `${LABEL[e]}: ${v}`).join(" · ")}`;
}

// ---------------------------------------------------------------- Datos y metodologia
const RELEASE_FILES = [
  ["Electoral", ["results_seccion.parquet", "results_municipio.parquet", "results_provincia.parquet", "results_mesa.parquet", "party_mapping.parquet", "manifest_electoral.json"]],
  ["Socioeconómico", ["ine_renta_cusec.parquet", "ine_demografia_cusec.parquet", "empleo_vivienda_mun.parquet", "manifest_socioeconomic.json"]],
  ["Cartografía", ["geo_features_cusec.parquet", "provincias.geojson", "municipios.geojson", "web_geo_secciones.tar.gz", "manifest_geo.json"]],
  ["Análisis", ["duncan_davis_bounds.parquet", "ecological_profiles.parquet", "vote_transfers_2023_2026.parquet", "extreme_sections.parquet",
    "multivariable_shap.parquet", "socioeconomic_deciles.parquet", "ecological_profiles_stratified.parquet", "micro_archetypes.parquet",
    "micro_archetypes_units.parquet", "split_ticket.parquet", "mesa_anomalies.parquet", "manifest_analysis.json", "manifest_site.json"]],
];
const METHOD_LABELS = {
  duncan_davis: "Cotas Duncan–Davis", rxc: "Inferencia ecológica RxC", extremes: "Secciones extremas", shap: "SHAP + WLS",
  stratified: "Perfiles estratificados", archetypes: "Micro-arquetipos", mesas: "Anomalías de mesa", split_ticket: "Voto dividido",
  categorias_censo: "Categorías sobre censo",
};

function granRow(name, g) {
  if (!g) return [esc(name), "—", "—", "—", "no disponible"];
  const cov = Object.entries(g.coverage_censo || {}).map(([e, v]) => `${LABEL[e] || e}: ${fmt.pct(v * 100)}`).join("<br>");
  return [esc(name), unitLabel(g.unit), fmt.int(g.n_units), cov || "—", esc((g.fallback_reasons || []).join("; ")) || "—"];
}

function initDatos() {
  const m = state.manifest;
  const root = document.getElementById("datos-root");
  if (!m) {
    root.innerHTML = notice("No se encontró <code>manifest.json</code>: el pipeline aún no ha publicado datos.", "empty");
    return;
  }
  const g = m.granularity || {};
  const gRows = [
    ...ELECTIONS.map((e) => granRow(`Perfiles ${LABEL[e]}`, g.profiles?.[e])),
    granRow("Transferencias 2023→2026", g.transfers),
    granRow("Análisis comunes (extremos, SHAP, arquetipos)", g.common),
  ];
  const terr = m.territorial || {};
  const terrRow = (k, label) => {
    const t = terr[k];
    if (!t) return [label, "—"];
    return [label, t.available ? `disponible${t.n_secciones ? ` · ${fmt.int(t.n_secciones)} secciones` : ""}${t.n_mesas ? ` · ${fmt.int(t.n_mesas)} mesas, ${fmt.int(t.n_anomalias)} anomalías` : ""}${t.elections ? ` · ${t.elections.map((e) => LABEL[e] || e).join(", ")}` : ""}`
      : `no disponible: ${esc(t.reason || "")}`];
  };
  const outputs = Object.entries(m.outputs || {}).map(([k, v]) => [esc(k), `${fmt.num(v.bytes / 1024, 0)} KB`]);
  const lazy = Object.entries(m.lazy_outputs || {}).map(([k, v]) => [esc(k), `${v.files} ficheros · ${fmt.num(v.bytes / 1048576, 1)} MB`]);
  const links = RELEASE_FILES.map(([grp, files]) => `<h3>${grp}</h3><div class="dl-list">${files.map((f) => `<a href="${RELEASE_DL}${f}" rel="noopener">${f}</a>`).join("")}</div>`).join("");
  root.innerHTML = `
    <div class="grid-2">
      <article class="card"><h3>Estado de los datos</h3>
        ${table(["Elección", "Estado"], ELECTIONS.map((e) => [LABEL[e], statusBadge(m.data_status?.[e])]), "left")}
        <p class="meta-line">Estado del pipeline: <strong>${esc(m.status || "—")}</strong> · generado ${esc(m.generated_at || "—")} · bootstrap ${esc(m.n_boot ?? "—")} réplicas</p>
        ${(m.missing_inputs || []).length ? notice(`Insumos ausentes: ${m.missing_inputs.map(esc).join(", ")}`, "warn") : ""}
        ${(m.warnings || []).length ? notice(`Avisos: ${m.warnings.map(esc).join(" · ")}`, "warn") : ""}
        ${m.errors && Object.keys(m.errors).length ? notice(`Módulos con error en la última ejecución: ${Object.keys(m.errors).map(esc).join(", ")}`, "warn") : ""}
      </article>
      <article class="card"><h3>Descargas (GitHub Releases · <a href="${RELEASE_URL}" rel="noopener">data-latest</a>)</h3>
        <p class="meta-line">Parquet comprimido con zstd, legible con pandas, Polars, DuckDB o R (arrow).</p>${links}</article>
    </div>
    <article class="card"><h3>Cobertura y granularidad</h3>
      ${table(["Análisis", "Unidad", "Unidades", "Cobertura del censo", "Motivo de degradación"], gRows)}
      ${table(["Capa territorial", "Estado"], [terrRow("secciones_data", "Resultados por sección"), terrRow("mesas", "Mesas electorales"), terrRow("split_ticket", "Congreso vs Senado")], "left")}
    </article>
    <article class="card"><h3>Metodología</h3>
      <dl class="method">${Object.entries(m.methodology || {}).map(([k, v]) => `<dt>${esc(METHOD_LABELS[k] || k)}</dt><dd>${esc(v)}</dd>`).join("")}</dl>
      <p class="meta-line" style="margin-top:12px">${epi("observed", "bounds_exact", "ecological_inferred")}</p>
    </article>
    <div class="grid-2">
      <article class="card"><h3>Limitaciones honestas</h3><ul class="clean">${(m.limitations || []).map((l) => `<li>${esc(l)}</li>`).join("")}</ul></article>
      <article class="card"><h3>Lo que no se puede saber sin encuestas</h3>
        ${table(["Variable", "Motivo"], (m.not_identifiable || []).map((r) => [esc(r.variable), `<span style="white-space:normal">${esc(r.motivo)}</span>`]), "left")}</article>
    </div>
    <div class="grid-2">
      <article class="card"><h3>Ficheros de la web (carga inicial y por pestaña)</h3>${table(["Fichero", "Tamaño"], outputs, "left")}</article>
      <article class="card"><h3>Ficheros por provincia (bajo demanda)</h3>${lazy.length ? table(["Carpeta", "Volumen"], lazy, "left") : notice("Sin ficheros por provincia en esta versión.", "empty")}</article>
    </div>
    <article class="card"><h3>Fuentes oficiales</h3><ul class="clean">
      <li>Ministerio del Interior, Infoelectoral: resultados por mesa, sección, municipio y provincia.</li>
      <li>Resultados provisionales del 29N 2026: difusión oficial de la noche electoral.</li>
      <li>INE: Atlas de Distribución de Renta de los Hogares, Estadística del Padrón Continuo, Censo de Población y Viviendas, seccionado censal.</li>
      <li>SEPE: paro registrado por municipio. Seguridad Social: afiliación por régimen.</li>
      <li>MIVAU: precios de vivienda y alquiler.</li>
    </ul></article>`;
}

async function main() {
  document.querySelector(".tabs").addEventListener("click", (ev) => {
    const btn = ev.target.closest("button[data-tab]");
    if (btn) openTab(btn.dataset.tab);
  });
  document.querySelector(".tabs").addEventListener("keydown", (ev) => {
    if (!["ArrowRight", "ArrowLeft"].includes(ev.key)) return;
    const btns = [...document.querySelectorAll(".tabs button")];
    const i = btns.indexOf(document.activeElement);
    if (i < 0) return;
    const next = btns[(i + (ev.key === "ArrowRight" ? 1 : btns.length - 1)) % btns.length];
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
    document.getElementById("tab-resumen").insertAdjacentHTML("afterbegin",
      notice("Los datos todavía no se han generado. El pipeline de GitHub Actions los publicará en <code>site_data/</code>.", "warn"));
  }
  openTab(location.hash.slice(1) || "resumen");
}

main();
