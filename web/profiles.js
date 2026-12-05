// Pestana "Quien vota a quien": perfiles de voto, barrios extremos y tipos de barrios y pueblos.
import {
  ELECTIONS, LABEL, CCAA, ENTORNO, load, plot, fmt, esc, epi, statusBadge, unitLabel, notice, empty, options, table,
  tableToggle, howTo, pills, compareBars, onOpen, color, pname, rgba, fmtVar, VAR_LABELS,
} from "./common.js";

const DIMENSIONS = [
  ["Edad", ["edad", "edad_80"]],
  ["Renta", ["renta_decil", "delta_renta_decil"]],
  ["Pensiones", ["pensiones_decil"]],
  ["Estudios", ["estudios", "estudios_decil"]],
  ["Inmigración", ["extranjeros_decil", "delta_extranjeros_decil"]],
  ["Vivienda y hogar", ["alquiler_decil", "unipersonales_decil", "tamano_hogar_decil"]],
  ["Trabajo", ["autonomos_decil", "agrario_decil", "paro_decil"]],
  ["Ciudad o pueblo", ["densidad_decil"]],
];
const SET_LABELS = {
  edad: "Edad", edad_80: "Mayores de 80", renta_decil: "Renta por persona", delta_renta_decil: "Subida de la renta en 5 años",
  pensiones_decil: "Peso de las pensiones", estudios: "Estudios universitarios", estudios_decil: "Nivel de estudios del barrio",
  extranjeros_decil: "Población extranjera", delta_extranjeros_decil: "Aumento de extranjeros", alquiler_decil: "Viviendas de alquiler",
  unipersonales_decil: "Personas que viven solas", tamano_hogar_decil: "Tamaño del hogar", autonomos_decil: "Autónomos",
  agrario_decil: "Trabajo en el campo", paro_decil: "Paro", densidad_decil: "Densidad de población",
};
const SET_VAR = {
  renta_decil: "renta_neta_media_persona", delta_renta_decil: "delta_renta_5y_pct", pensiones_decil: "pct_ingresos_pensiones",
  estudios_decil: "pct_estudios_superiores", extranjeros_decil: "pct_extranjeros", delta_extranjeros_decil: "delta_extranjeros_5y_pp",
  alquiler_decil: "pct_viviendas_alquiler", unipersonales_decil: "pct_hogares_unipersonales", tamano_hogar_decil: "tamano_medio_hogar",
  autonomos_decil: "pct_autonomos_reta", agrario_decil: "pct_afiliados_agrario", paro_decil: "tasa_paro_registrado",
  densidad_decil: "densidad_hab_km2",
};
const GROUP_NAMES = { superiores: "Con estudios universitarios", no_superiores: "Sin estudios universitarios", "65+": "65 años o más", "80+": "80 años o más" };

let P = null; // profiles.json
let S = null; // profiles_stratified.json
const ui = { election: null, scope: "ES", dim: null, set: null, group: null, party: null, mode: "pg" };

const setLabel = (k, entry) => SET_LABELS[k] || entry?.label || k;

function groupLabel(gs, g, entry, long = false) {
  const m = /^D(\d+)$/.exec(g);
  if (!m) {
    if (GROUP_NAMES[g]) return GROUP_NAMES[g];
    return /^\d/.test(g) && gs?.startsWith("edad") ? `${g.replace("-", " a ")} años` : g;
  }
  const n = Number(m[1]);
  const total = entry?.groups?.length || 10;
  const tag = n === 1 ? " (más bajo)" : n === total ? " (más alto)" : "";
  if (!long) return `Tramo ${n}${tag}`;
  const up = entry?.decile_upper_values?.[g];
  const v = SET_VAR[gs];
  return `Tramo ${n}${tag}${up != null && v ? `, hasta ${fmtVar(v, up)}` : ""}`;
}

function scopeLabel(st) {
  if (st.kind === "ccaa") return CCAA[st.ccaa] || st.ccaa;
  if (st.kind === "entorno") return ENTORNO[st.entorno] || st.entorno;
  return `${CCAA[st.ccaa] || st.ccaa} · ${ENTORNO[st.entorno] || st.entorno}`;
}

function currentSets() {
  if (ui.scope === "ES") return P?.elections?.[ui.election]?.group_sets || {};
  return S?.elections?.[ui.election]?.strata?.[ui.scope]?.group_sets || {};
}

function fillScope() {
  const strata = S?.elections?.[ui.election]?.strata || {};
  const kinds = { ccaa: [], entorno: [], ccaa_entorno: [] };
  Object.entries(strata).forEach(([id, st]) => kinds[st.kind]?.push([id, scopeLabel(st)]));
  Object.values(kinds).forEach((l) => l.sort((a, b) => a[1].localeCompare(b[1], "es")));
  if (ui.scope !== "ES" && !strata[ui.scope]) ui.scope = "ES";
  const sel = document.getElementById("pf-scope");
  sel.innerHTML = `<option value="ES">Toda España</option>`
    + [["Ciudades, zonas intermedias y pueblos", kinds.entorno], ["Comunidades autónomas", kinds.ccaa], ["Comunidad y tipo de zona", kinds.ccaa_entorno]]
      .filter(([, l]) => l.length).map(([lab, l]) => `<optgroup label="${lab}">${options(l, ui.scope)}</optgroup>`).join("");
  sel.value = ui.scope;
  sel.disabled = !Object.keys(strata).length;
}

function dimsAvailable() {
  const sets = currentSets();
  const known = new Set(DIMENSIONS.flatMap(([, l]) => l));
  const dims = DIMENSIONS.map(([lab, l]) => [lab, l.filter((k) => sets[k])]).filter(([, l]) => l.length);
  const extra = Object.keys(sets).filter((k) => !known.has(k));
  if (extra.length) dims.push(["Otros rasgos", extra]);
  return dims;
}

function fillDims() {
  const dims = dimsAvailable();
  if (!dims.find(([lab]) => lab === ui.dim)) ui.dim = dims[0]?.[0] || null;
  pills("pf-dim", dims.map(([lab]) => [lab, lab]), ui.dim, (v) => { ui.dim = v; fillSets(); render(); }, "Rasgo");
  fillSets();
}

function fillSets() {
  const sets = currentSets();
  const list = dimsAvailable().find(([lab]) => lab === ui.dim)?.[1] || [];
  if (!list.includes(ui.set)) ui.set = list[0] || null;
  document.getElementById("pf-set-wrap").hidden = list.length < 2;
  pills("pf-set", list.map((k) => [k, setLabel(k, sets[k])]), ui.set, (v) => { ui.set = v; fillPick(); render(); }, "Medido por");
  fillPick();
}

function partiesOf(entry) {
  return [...new Set(entry?.rows?.map((r) => r.party) || [])];
}

// En "a quien vota cada grupo" se elige grupo; en "como son los votantes" se elige partido.
function fillPick() {
  const entry = currentSets()[ui.set];
  const label = document.getElementById("pf-pick-label");
  if (ui.mode === "pg") {
    const groups = entry?.groups || [];
    if (!groups.includes(ui.group)) ui.group = groups[0] || null;
    label.textContent = "Grupo";
    pills("pf-group", groups.map((g) => [g, groupLabel(ui.set, g, entry)]), ui.group, (v) => { ui.group = v; render(); }, "Grupo");
  } else {
    const parties = partiesOf(entry).filter((p) => p !== "ABSTENCION");
    if (!parties.includes(ui.party)) ui.party = parties[0] || null;
    label.textContent = "Partido";
    pills("pf-group", parties.map((p) => [p, pname(p), color(p)]), ui.party, (v) => { ui.party = v; render(); }, "Partido");
  }
}

const rangeTxt = (r) => (r ? `${fmt.num(r[0])} – ${fmt.num(r[1])} %` : "—");

function render() {
  const entry = currentSets()[ui.set];
  const statusEl = document.getElementById("pf-status");
  if (!entry) {
    statusEl.innerHTML = notice("No hay datos para esta combinación. Prueba con otra elección o zona.", "empty");
    empty("chart-perfil", "Sin datos");
    document.getElementById("pf-table").innerHTML = "";
    return;
  }
  const el = P?.elections?.[ui.election];
  const strat = ui.scope !== "ES" ? S.elections[ui.election].strata[ui.scope] : null;
  const observed = entry.type === "contextual_decile";
  const gran = strat ? { unit: S.elections[ui.election].unit, n_units: strat.n_units } : el?.granularity;
  document.getElementById("pf-epi").innerHTML = observed ? epi("observed") : epi("estimate");
  statusEl.innerHTML = (observed
    ? notice("Aquí los grupos son barrios, no personas: ordenamos los barrios por este rasgo y los partimos en diez tramos con el mismo número de votantes. Su voto es el oficial, sin estimar.", "info")
    : "")
    + `<p class="meta-line">${LABEL[ui.election]} ${statusBadge(strat ? S.elections[ui.election].data_status : el?.data_status)}`
    + `${gran?.n_units ? ` · calculado con ${fmt.int(gran.n_units)} ${unitLabel(gran.unit, true)}` : ""}${strat ? ` · ${esc(scopeLabel(strat))}` : ""}</p>`;

  const pg = ui.mode === "pg";
  const k = pg ? ["p_party_given_group", "ci", "dd"] : ["p_group_given_party", "ci_gp", "dd_gp"];
  const rows = pg ? entry.rows.filter((r) => r.group === ui.group)
    : entry.groups.map((g) => entry.rows.find((r) => r.group === g && r.party === ui.party)).filter(Boolean);
  const gl = groupLabel(ui.set, ui.group, entry, true);
  document.getElementById("pf-title").textContent = pg
    ? `De cada 100 personas del grupo «${gl}», cuántas votan a cada partido`
    : `De cada 100 votantes de ${pname(ui.party)}, cuántos son de cada grupo`;
  document.getElementById("pf-hint").textContent = pg
    ? "Cuenta a todas las personas con derecho a voto, también a las que no votaron."
    : `Reparto de los votantes de ${pname(ui.party)} entre los grupos de «${setLabel(ui.set, entry)}».`;

  const y = rows.map((r) => (pg ? pname(r.party) : groupLabel(ui.set, r.group, entry)));
  const cols = rows.map((r) => color(pg ? r.party : ui.party));
  const est = rows.map((r) => r[k[0]]);
  const dd = rows.map((r) => r[k[2]]);
  const ci = rows.map((r) => r[k[1]]);
  const custom = rows.map((r, i) => [rangeTxt(ci[i]), rangeTxt(dd[i])]);
  const hover = observed ? "%{y}: %{x:.1f} %<extra></extra>"
    : "%{y}<br><b>%{x:.1f} %</b><br>Margen de error: %{customdata[0]}<br>Rango seguro: %{customdata[1]}<extra></extra>";
  const data = [];
  if (dd.some(Boolean)) {
    data.push({
      type: "bar", orientation: "h", name: "Rango seguro", y, base: dd.map((d) => (d ? d[0] : null)),
      x: dd.map((d) => (d ? Math.max(d[1] - d[0], 0.3) : null)), width: 0.78,
      marker: { color: cols.map((c) => rgba(c, 0.16)), line: { color: cols.map((c) => rgba(c, 0.45)), width: 1 } },
      customdata: custom, hovertemplate: hover,
    });
  }
  data.push({
    type: "bar", orientation: "h", name: "Estimación", y, x: est, width: 0.42, marker: { color: cols },
    text: est.map((v) => (v != null ? fmt.pct(v, 0) : "")), textposition: "outside", cliponaxis: false,
    customdata: custom, hovertemplate: hover,
  });
  const node = document.getElementById("chart-perfil");
  node.style.height = `${Math.max(320, rows.length * 42 + 60)}px`;
  plot(node, data, { barmode: "overlay", showlegend: false, xaxis: { ticksuffix: " %", rangemode: "tozero" },
    yaxis: { autorange: "reversed", automargin: true }, margin: { l: 10, r: 56, t: 10, b: 40 } });
  document.querySelector("#tab-perfiles .legend-note").hidden = observed || !dd.some(Boolean);

  document.getElementById("pf-table").innerHTML = tableToggle(table(
    [pg ? "Partido" : "Grupo", "Estimación", "Margen de error", "Rango seguro (mín–máx)", "Votos"],
    rows.map((r, i) => [esc(y[i]), fmt.pct(est[i]), rangeTxt(ci[i]), rangeTxt(dd[i]), fmt.int(r.votes)])));
  document.getElementById("pf-how").innerHTML = howTo(`
    <p><strong>Estimación con datos reales.</strong> Usamos la inferencia ecológica RxC: cruza el resultado oficial de cada ${unitLabel(gran?.unit)} con su composición (edad, estudios…) del INE y busca el reparto de voto por grupo que mejor encaja con todos a la vez. El margen de error es un intervalo de confianza del 95 % por bootstrap${strat ? ` por bloques de ${unitLabel(strat.block_type)} (${fmt.int(strat.n_boot)} réplicas)` : ""}.</p>
    <p><strong>Rango seguro.</strong> Son las cotas de Duncan–Davis: el mínimo y el máximo que permite la aritmética en cada zona. El valor real está dentro sí o sí.</p>
    ${observed ? "<p><strong>Tramos de barrios.</strong> En esta dimensión los grupos son deciles de electorado según el valor del barrio; su voto es el observado.</p>" : ""}
    ${entry.fit_r2 != null ? `<p>Ajuste del modelo en esta zona: R² = ${fmt.num(entry.fit_r2, 2)}.</p>` : ""}
    ${P?.not_identifiable?.length ? `<p>No identificable sin encuestas: ${P.not_identifiable.map((x) => esc(x.variable || x)).join(", ")}.</p>` : ""}`);
  onOpen("pf-heat-wrap", renderHeat);
}

function renderHeat() {
  const entry = currentSets()[ui.set];
  if (!entry) return;
  const key = ui.mode === "pg" ? "p_party_given_group" : "p_group_given_party";
  const parties = partiesOf(entry);
  const z = entry.groups.map((g) => parties.map((p) => entry.rows.find((r) => r.group === g && r.party === p)?.[key] ?? null));
  plot("chart-perfil-heat", [{
    type: "heatmap", z, x: parties.map(pname), y: entry.groups.map((g) => groupLabel(ui.set, g, entry)), colorscale: "YlGnBu", reversescale: true,
    text: z.map((r) => r.map((v) => (v == null ? "" : fmt.num(v, 0)))), texttemplate: "%{text}",
    hovertemplate: "%{y}<br>%{x}: %{z:.1f} %<extra></extra>", colorbar: { ticksuffix: " %", thickness: 12 },
  }], { margin: { l: 10, r: 10, t: 10, b: 60 }, yaxis: { autorange: "reversed", automargin: true } });
}

function bindProfiles() {
  const els = ELECTIONS.filter((e) => P?.elections?.[e]);
  ui.election = els[els.length - 1];
  pills("pf-mode", [["pg", "¿A quién vota cada grupo?"], ["gp", "¿Cómo son los votantes de cada partido?"]], ui.mode,
    (v) => { ui.mode = v; fillPick(); render(); }, "Pregunta");
  pills("pf-election", els.map((e) => [e, LABEL[e]]), ui.election, (v) => { ui.election = v; fillScope(); fillDims(); render(); }, "Elección");
  document.getElementById("pf-scope").onchange = (e) => { ui.scope = e.target.value; fillDims(); render(); };
  fillScope();
  fillDims();
  render();
}

// ---------------------------------------------------------------- Barrios extremos
let X = null;
const ext = { key: null, top: "1" };

function renderExtremes() {
  const v = X.variables.find((x) => x.key === ext.key);
  const t = v?.tops?.[ext.top] || v?.tops?.[Object.keys(v?.tops || {})[0]];
  if (!t) {
    empty("chart-extremos", "Sin datos para esta selección.");
    return;
  }
  document.getElementById("ext-title").textContent = `${v.label}: el ${ext.top} % más extremo`;
  const part = t.results.find((r) => r.party === "PARTICIPACION");
  document.getElementById("ext-meta").innerHTML = `${fmt.int(t.n_units)} ${unitLabel(X.granularity?.unit || X.unit || "cusec", true)} con ${fmt.int(t.censo)} personas con derecho a voto.`
    + ` Aquí la media es ${fmtVar(v.variable, t.var_mean)}; en el conjunto de España, ${fmtVar(v.variable, t.var_national_median)}.`
    + (part ? ` Participación: ${fmt.pct(part.pct_2023)} en 2023 y ${fmt.pct(part.pct_2026)} en 2026.` : "");
  const res = t.results.filter((r) => r.party !== "PARTICIPACION");
  compareBars("chart-extremos", res.map((r) => ({ party: r.party, a: r.pct_2023, b: r.pct_2026 })));
  document.getElementById("ext-table").innerHTML = tableToggle(table(["Partido", "2023", "2026", "Cambio"],
    res.map((r) => [`<span class="sw" style="background:${color(r.party)}"></span>${esc(pname(r.party))}`, fmt.pct(r.pct_2023), fmt.pct(r.pct_2026),
      r.delta_pp != null ? fmt.pp(r.delta_pp) : "—"])));
}

function bindExtremes() {
  document.getElementById("ext-epi").innerHTML = epi("observed");
  if (!X?.variables?.length) {
    empty("chart-extremos", "Todavía no hay barrios extremos calculados.");
    return;
  }
  ext.key = X.variables[0].key;
  const sel = document.getElementById("ext-var");
  sel.innerHTML = options(X.variables.map((v) => [v.key, v.label]), ext.key);
  sel.onchange = () => { ext.key = sel.value; renderExtremes(); };
  pills("ext-top", [["1", "El 1 % más extremo"], ["5", "El 5 %"]], ext.top, (v) => { ext.top = v; renderExtremes(); }, "Cuántos barrios");
  renderExtremes();
}

// ---------------------------------------------------------------- Tipos de barrios y pueblos
let A = null;

function stackBar(results, key) {
  const r = results.filter((x) => x[key] != null && x.party !== "PARTICIPACION").sort((a, b) => b[key] - a[key]);
  const tot = r.reduce((s, x) => s + x[key], 0) || 1;
  return `<div class="stack" aria-hidden="true">${r.map((x) => `<div style="width:${(100 * x[key]) / tot}%;background:${color(x.party)}" title="${esc(pname(x.party))} ${fmt.pct(x[key])}"></div>`).join("")}</div>`;
}

function renderArchetype(id) {
  const a = A.archetypes.find((x) => String(x.id) === String(id));
  if (!a) return;
  document.querySelectorAll(".arch-card").forEach((c) => c.setAttribute("aria-pressed", String(c.dataset.id === String(id))));
  document.getElementById("arch-title").textContent = a.label;
  document.getElementById("arch-meta").textContent = `${fmt.int(a.n_units)} ${unitLabel(A.meta?.unit || "cusec", true)} · ${fmt.int(a.poblacion)} habitantes`
    + ` · participación ${fmt.pct(a.participacion_2023)} en 2023 y ${fmt.pct(a.participacion_2026)} en 2026`;
  compareBars("chart-arch", a.results.map((r) => ({ party: r.party, a: r.pct_2023, b: r.pct_2026 })));
  const prof = Object.entries(a.profile || {}).map(([k, v]) => [esc(VAR_LABELS[k] || k), fmtVar(k, v, true)]);
  document.getElementById("arch-profile").innerHTML = tableToggle(table(["Rasgo (media de estos barrios)", "Valor"], prof, "left"), "Ver cómo son estos barrios en cifras");
}

function bindArchetypes() {
  document.getElementById("arch-epi").innerHTML = epi("observed");
  if (!A?.archetypes?.length) {
    document.getElementById("arch-cards").innerHTML = notice("Todavía no hay tipos de barrios calculados.", "empty");
    document.getElementById("arch-detail").hidden = true;
    document.getElementById("arch-heat-wrap").hidden = true;
    return;
  }
  const key = A.archetypes.some((a) => a.results.some((r) => r.pct_2026 != null)) ? "pct_2026" : "pct_2023";
  document.getElementById("arch-cards").innerHTML = A.archetypes.map((a) => {
    const win = a.results.filter((r) => r[key] != null && r.party !== "PARTICIPACION" && r.party !== "OTROS").sort((x, y) => y[key] - x[key])[0];
    return `<button type="button" class="arch-card" data-id="${esc(a.id)}" aria-pressed="false">
      <span class="ac-title">${esc(a.label)}</span>
      <span class="ac-meta">${fmt.int(a.n_units)} ${unitLabel(A.meta?.unit || "cusec", true)} · ${fmt.int(a.poblacion)} habitantes</span>
      <span class="ac-traits">${(a.descriptors || []).slice(0, 3).map((d) => `<span>${esc(d.text)}</span>`).join("")}</span>
      ${stackBar(a.results, key)}
      ${win ? `<span class="ac-win"><span class="sw" style="background:${color(win.party)};margin:0"></span>Gana ${esc(pname(win.party))} con el ${fmt.pct(win[key], 0)}</span>` : ""}
    </button>`;
  }).join("");
  document.querySelectorAll(".arch-card").forEach((c) => {
    c.onclick = () => {
      renderArchetype(c.dataset.id);
      // El detalle queda debajo de todas las tarjetas: se lleva a la vista para que se note el cambio.
      document.getElementById("arch-detail").scrollIntoView({ block: "nearest", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
    };
  });
  renderArchetype(A.archetypes[0].id);
  onOpen("arch-heat-wrap", () => {
    const parties = [...new Set(A.archetypes.flatMap((a) => a.results.map((r) => r.party)))].filter((p) => p !== "PARTICIPACION");
    const z = A.archetypes.map((a) => parties.map((p) => a.results.find((r) => r.party === p)?.delta_pp ?? null));
    const lim = Math.max(1, ...z.flat().filter((v) => v != null).map(Math.abs));
    plot("chart-arch-all", [{
      type: "heatmap", z, x: parties.map(pname), y: A.archetypes.map((a) => a.label), zmin: -lim, zmax: lim,
      colorscale: [[0, "#c0262d"], [0.5, "#f7f7f7"], [1, "#15803d"]],
      text: z.map((r) => r.map((v) => (v == null ? "" : fmt.signed1(v)))), texttemplate: "%{text}",
      hovertemplate: "%{y}<br>%{x}: %{text} puntos<extra></extra>", colorbar: { title: "puntos", thickness: 12 },
    }], { margin: { l: 10, r: 10, t: 10, b: 60 }, yaxis: { autorange: "reversed", automargin: true } });
  });
}

export async function init() {
  [P, S, X, A] = await Promise.all([load("profiles.json"), load("profiles_stratified.json"), load("extremes.json"), load("archetypes.json")]);
  if (P?.elections && Object.keys(P.elections).length) bindProfiles();
  else {
    document.getElementById("pf-status").innerHTML = notice("Los perfiles de voto todavía no se han calculado.", "empty");
    empty("chart-perfil", "Sin datos");
  }
  if (X) bindExtremes(); else empty("chart-extremos", "Sin datos de barrios extremos.");
  if (A) bindArchetypes(); else document.getElementById("arch-cards").innerHTML = notice("Sin datos de tipos de barrios.", "empty");
}
