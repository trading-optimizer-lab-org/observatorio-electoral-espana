// Pestana 2: perfiles (Duncan-Davis + RxC), secciones extremas y micro-arquetipos.
import {
  ELECTIONS, LABEL, CCAA, ENTORNO, load, plot, fmt, esc, epi, epiFrom, statusBadge, unitLabel, notice, empty,
  options, table, color, pname, rgba, fmtVar, VAR_LABELS,
} from "./common.js";

const DIMENSIONS = [
  ["Edad", ["edad", "edad_80"]],
  ["Renta", ["renta_decil", "delta_renta_decil"]],
  ["Pensiones", ["pensiones_decil"]],
  ["Estudios", ["estudios", "estudios_decil"]],
  ["Inmigración", ["extranjeros_decil", "delta_extranjeros_decil"]],
  ["Alquiler frente a propiedad", ["alquiler_decil", "unipersonales_decil", "tamano_hogar_decil"]],
  ["Autónomos, agrario y paro", ["autonomos_decil", "agrario_decil", "paro_decil"]],
  ["Territorio", ["densidad_decil"]],
];
const SET_VAR = {
  renta_decil: "renta_neta_media_persona", delta_renta_decil: "delta_renta_5y_pct", pensiones_decil: "pct_ingresos_pensiones",
  estudios_decil: "pct_estudios_superiores", extranjeros_decil: "pct_extranjeros", delta_extranjeros_decil: "delta_extranjeros_5y_pp",
  alquiler_decil: "pct_viviendas_alquiler", unipersonales_decil: "pct_hogares_unipersonales", tamano_hogar_decil: "tamano_medio_hogar",
  autonomos_decil: "pct_autonomos_reta", agrario_decil: "pct_afiliados_agrario", paro_decil: "tasa_paro_registrado",
  densidad_decil: "densidad_hab_km2",
};
const GROUP_NAMES = { superiores: "Con estudios superiores", no_superiores: "Sin estudios superiores", "65+": "65 o más", "80+": "80 o más" };

let P = null; // profiles.json
let S = null; // profiles_stratified.json
const ui = { election: null, scope: "ES", set: null, group: null, mode: "pg" };

function groupLabel(gs, g, entry) {
  const m = /^D(\d+)$/.exec(g);
  if (!m) return GROUP_NAMES[g] || g;
  const up = entry?.decile_upper_values?.[g];
  const v = SET_VAR[gs];
  return `Decil ${m[1]}${up != null && v ? ` (hasta ${fmtVar(v, up)})` : ""}`;
}

function scopeLabel(id, st) {
  if (st.kind === "ccaa") return `CCAA · ${CCAA[st.ccaa] || st.ccaa}`;
  if (st.kind === "entorno") return `Entorno · ${ENTORNO[st.entorno] || st.entorno}`;
  return `${CCAA[st.ccaa] || st.ccaa} · ${ENTORNO[st.entorno] || st.entorno}`;
}

function currentSets() {
  if (ui.scope === "ES") return P?.elections?.[ui.election]?.group_sets || {};
  return S?.elections?.[ui.election]?.strata?.[ui.scope]?.group_sets || {};
}

function fillScope() {
  const strata = S?.elections?.[ui.election]?.strata || {};
  const kinds = { ccaa: [], entorno: [], ccaa_entorno: [] };
  Object.entries(strata).forEach(([id, st]) => kinds[st.kind]?.push([id, scopeLabel(id, st)]));
  const sel = document.getElementById("pf-scope");
  if (!kinds.ccaa.length && !kinds.entorno.length) ui.scope = "ES";
  if (ui.scope !== "ES" && !strata[ui.scope]) ui.scope = "ES";
  sel.innerHTML = `<option value="ES">Nacional</option>`
    + [["Urbano · Intermedio · Rural", kinds.entorno], ["Comunidades autónomas", kinds.ccaa], ["CCAA × entorno", kinds.ccaa_entorno]]
      .filter(([, l]) => l.length).map(([lab, l]) => `<optgroup label="${lab}">${options(l, ui.scope)}</optgroup>`).join("");
  sel.value = ui.scope;
}

function fillSets() {
  const sets = currentSets();
  const known = new Set(DIMENSIONS.flatMap(([, l]) => l));
  const groups = DIMENSIONS.map(([lab, l]) => [lab, l.filter((k) => sets[k])]).filter(([, l]) => l.length);
  const extra = Object.keys(sets).filter((k) => !known.has(k));
  if (extra.length) groups.push(["Otras", extra]);
  if (!sets[ui.set]) ui.set = groups[0]?.[1][0] || null;
  document.getElementById("pf-set").innerHTML = groups.map(([lab, l]) =>
    `<optgroup label="${lab}">${options(l.map((k) => [k, sets[k].label || k]), ui.set)}</optgroup>`).join("");
  fillGroups();
}

function fillGroups() {
  const entry = currentSets()[ui.set];
  const groups = entry?.groups || [];
  if (!groups.includes(ui.group)) ui.group = groups[0] || null;
  document.getElementById("pf-group").innerHTML = options(groups.map((g) => [g, groupLabel(ui.set, g, entry)]), ui.group);
}

function renderProfile() {
  const sets = currentSets();
  const entry = sets[ui.set];
  const statusEl = document.getElementById("pf-status");
  if (!entry) {
    statusEl.innerHTML = notice("No hay perfiles para esta combinación de elección y ámbito.", "empty");
    empty("chart-perfil", "Sin datos");
    empty("chart-perfil-heat", "Sin datos");
    return;
  }
  const el = P?.elections?.[ui.election];
  const strat = ui.scope !== "ES" ? S.elections[ui.election].strata[ui.scope] : null;
  const type = entry.type || "compositional";
  const lvl = strat ? "ecological_inferred + bounds_exact" : entry.epistemic_level;
  const gran = strat ? { unit: S.elections[ui.election].unit, n_units: strat.n_units } : el?.granularity;
  statusEl.innerHTML = `<p class="meta-line">${epiFrom(type === "contextual_decile" ? "observed" : lvl)} · ${LABEL[ui.election]} ${statusBadge(strat ? S.elections[ui.election].data_status : el?.data_status)}`
    + ` · unidad: ${unitLabel(gran?.unit)}${gran?.n_units ? ` (${fmt.int(gran.n_units)} unidades)` : ""}`
    + `${strat ? ` · censo del estrato ${fmt.int(strat.censo)} · bootstrap por ${unitLabel(strat.block_type)}` : ""}`
    + `${entry.fit_r2 != null ? ` · R² del ajuste ${fmt.num(entry.fit_r2, 2)}` : ""}</p>`
    + (type === "contextual_decile" ? notice("Dimensión contextual: los grupos son deciles de electorado según el valor de la sección. El voto de cada decil es <strong>observado</strong>, no inferido.", "info") : "");

  const pg = ui.mode === "pg";
  const k = pg ? ["p_party_given_group", "ci", "dd"] : ["p_group_given_party", "ci_gp", "dd_gp"];
  const rows = entry.rows.filter((r) => r.group === ui.group);
  const parties = rows.map((r) => r.party);
  const y = parties.map(pname);
  const gl = groupLabel(ui.set, ui.group, entry);
  document.getElementById("pf-title").textContent = pg
    ? `Qué % del grupo «${gl}» vota a cada opción`
    : `Qué peso tiene el grupo «${gl}» dentro del electorado de cada opción`;
  document.getElementById("pf-hint").textContent = pg
    ? "P(partido | grupo): de cada 100 personas del grupo, cuántas votan a cada partido o se abstienen. Base: censo."
    : "P(grupo | partido): de cada 100 votantes de un partido, cuántos pertenecen al grupo.";
  const dd = rows.map((r) => r[k[2]]);
  const est = rows.map((r) => r[k[0]]);
  const ci = rows.map((r) => r[k[1]]);
  const data = [{
    type: "bar", orientation: "h", name: "Cota Duncan–Davis [mín, máx]", y, base: dd.map((d) => (d ? d[0] : null)),
    x: dd.map((d) => (d ? Math.max(d[1] - d[0], 0.15) : null)),
    marker: { color: parties.map((p) => rgba(color(p), 0.25)), line: { color: parties.map((p) => rgba(color(p), 0.6)), width: 1 } },
    customdata: dd.map((d) => (d ? [d[0], d[1]] : [null, null])),
    hovertemplate: "%{y}<br>Cota exacta: %{customdata[0]:.1f} % – %{customdata[1]:.1f} %<extra></extra>",
  }, {
    type: "scatter", mode: "markers", name: "Estimación RxC ± IC 95 %", y, x: est,
    marker: { color: parties.map(color), size: 11, line: { color: "#fff", width: 1.5 } },
    error_x: { type: "data", symmetric: false, array: est.map((v, i) => (ci[i] && v != null ? ci[i][1] - v : 0)),
      arrayminus: est.map((v, i) => (ci[i] && v != null ? v - ci[i][0] : 0)), color: "#1f2933", thickness: 1.5, width: 4 },
    customdata: ci.map((c) => (c ? [c[0], c[1]] : [null, null])),
    hovertemplate: "%{y}<br>Estimación: %{x:.1f} %<br>IC 95 %: %{customdata[0]:.1f} – %{customdata[1]:.1f} %<extra></extra>",
  }];
  plot("chart-perfil", data, { barmode: "overlay", xaxis: { title: "%", ticksuffix: " %", rangemode: "tozero" },
    yaxis: { autorange: "reversed" }, margin: { l: 110, r: 20, t: 10, b: 60 }, showlegend: true });

  const groups = entry.groups;
  const z = groups.map((g) => parties.map((p) => entry.rows.find((r) => r.group === g && r.party === p)?.[k[0]] ?? null));
  plot("chart-perfil-heat", [{
    type: "heatmap", z, x: y, y: groups.map((g) => groupLabel(ui.set, g, entry)), colorscale: "YlGnBu", reversescale: true,
    texttemplate: "%{z:.0f}", hovertemplate: "%{y}<br>%{x}: %{z:.1f} %<extra></extra>", colorbar: { ticksuffix: " %" },
  }], { margin: { l: 190, r: 20, t: 10, b: 60 }, yaxis: { autorange: "reversed" } });
}

function bindProfiles() {
  const els = ELECTIONS.filter((e) => P?.elections?.[e]);
  ui.election = els[els.length - 1];
  document.getElementById("pf-election").innerHTML = options(els.map((e) => [e, LABEL[e]]), ui.election);
  document.getElementById("pf-election").onchange = (e) => { ui.election = e.target.value; fillScope(); fillSets(); renderProfile(); };
  document.getElementById("pf-scope").onchange = (e) => { ui.scope = e.target.value; fillSets(); renderProfile(); };
  document.getElementById("pf-set").onchange = (e) => { ui.set = e.target.value; fillGroups(); renderProfile(); };
  document.getElementById("pf-group").onchange = (e) => { ui.group = e.target.value; renderProfile(); };
  document.querySelectorAll("#tab-perfiles [data-mode]").forEach((b) => {
    b.onclick = () => {
      ui.mode = b.dataset.mode;
      document.querySelectorAll("#tab-perfiles [data-mode]").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
      renderProfile();
    };
  });
  fillScope();
  fillSets();
  renderProfile();
}

// ---------------------------------------------------------------- Extremos
let X = null;
const ext = { key: null, top: "1" };

function renderExtremes() {
  const v = X.variables.find((x) => x.key === ext.key);
  const t = v?.tops?.[ext.top] || v?.tops?.[Object.keys(v?.tops || {})[0]];
  if (!t) {
    empty("chart-extremos", "Sin datos para esta selección.");
    return;
  }
  document.getElementById("ext-title").textContent = `${v.label}: top ${ext.top} % de las unidades`;
  const part = t.results.find((r) => r.party === "PARTICIPACION");
  document.getElementById("ext-meta").innerHTML = `${fmt.int(t.n_units)} de ${fmt.int(t.n_units_total)} unidades · censo ${fmt.int(t.censo)}`
    + ` · umbral ${fmtVar(v.variable, t.threshold)} · media del grupo ${fmtVar(v.variable, t.var_mean)} frente a mediana nacional ${fmtVar(v.variable, t.var_national_median)}`
    + (part ? ` · participación ${fmt.pct(part.pct_2023)} → ${fmt.pct(part.pct_2026)}` : "");
  const res = t.results.filter((r) => r.party !== "PARTICIPACION");
  const x = res.map((r) => pname(r.party));
  const tr = (yr, op) => ({ type: "bar", name: yr === "2023" ? "23J 2023" : "29N 2026", x, y: res.map((r) => r[`pct_${yr}`]),
    marker: { color: res.map((r) => color(r.party)), opacity: op }, hovertemplate: `%{x} ${yr}: %{y:.1f} %<extra></extra>` });
  plot("chart-extremos", [tr("2023", 0.4), tr("2026", 1)], { barmode: "group", yaxis: { ticksuffix: " %" } });
}

function bindExtremes() {
  document.getElementById("ext-epi").innerHTML = epi("observed");
  if (!X?.variables?.length) {
    empty("chart-extremos", "Todavía no hay secciones extremas calculadas.");
    return;
  }
  ext.key = X.variables[0].key;
  const sel = document.getElementById("ext-var");
  sel.innerHTML = options(X.variables.map((v) => [v.key, v.label]), ext.key);
  sel.onchange = () => { ext.key = sel.value; renderExtremes(); };
  document.querySelectorAll("#tab-perfiles [data-top]").forEach((b) => {
    b.onclick = () => {
      ext.top = b.dataset.top;
      document.querySelectorAll("#tab-perfiles [data-top]").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
      renderExtremes();
    };
  });
  renderExtremes();
}

// ---------------------------------------------------------------- Arquetipos
let A = null;

function renderArchetype(id) {
  const a = A.archetypes.find((x) => String(x.id) === String(id));
  if (!a) return;
  document.getElementById("arch-title").textContent = a.label;
  const prof = Object.entries(a.profile || {}).map(([k, v]) => [esc(VAR_LABELS[k] || k), fmtVar(k, v, true)]);
  document.getElementById("arch-profile").innerHTML = `<p class="meta-line">${fmt.int(a.n_units)} unidades · ${fmt.int(a.poblacion)} habitantes · censo ${fmt.int(a.censo)}`
    + ` · participación ${fmt.pct(a.participacion_2023)} → ${fmt.pct(a.participacion_2026)}</p>`
    + (a.descriptors?.length ? `<p class="meta-line">Rasgos: ${a.descriptors.map((d) => `${esc(d.text)} (z = ${fmt.num(d.z, 2)})`).join(" · ")}</p>` : "")
    + table(["Variable (media real)", "Valor"], prof, "left");
  const res = a.results.filter((r) => r.pct_2023 != null || r.pct_2026 != null);
  const x = res.map((r) => pname(r.party));
  const tr = (yr, op) => ({ type: "bar", name: yr === "2023" ? "23J 2023" : "29N 2026", x, y: res.map((r) => r[`pct_${yr}`]),
    marker: { color: res.map((r) => color(r.party)), opacity: op }, hovertemplate: `%{x} ${yr}: %{y:.1f} %<extra></extra>` });
  plot("chart-arch", [tr("2023", 0.4), tr("2026", 1)], { barmode: "group", yaxis: { ticksuffix: " %" } });
}

function bindArchetypes() {
  document.getElementById("arch-epi").innerHTML = epi("observed");
  if (!A?.archetypes?.length) {
    empty("chart-arch", "Todavía no hay micro-arquetipos calculados.");
    empty("chart-arch-all", "Sin datos");
    return;
  }
  const sel = document.getElementById("arch-select");
  sel.innerHTML = options(A.archetypes.map((a) => [String(a.id), `${a.label} (${fmt.int(a.n_units)} ${unitLabel(A.meta?.unit)})`]), String(A.archetypes[0].id));
  sel.onchange = () => renderArchetype(sel.value);
  renderArchetype(A.archetypes[0].id);
  const parties = [...new Set(A.archetypes.flatMap((a) => a.results.map((r) => r.party)))];
  const z = A.archetypes.map((a) => parties.map((p) => a.results.find((r) => r.party === p)?.delta_pp ?? null));
  const lim = Math.max(1, ...z.flat().filter((v) => v != null).map(Math.abs));
  plot("chart-arch-all", [{
    type: "heatmap", z, x: parties.map(pname), y: A.archetypes.map((a) => a.label), zmin: -lim, zmax: lim, colorscale: "RdBu",
    text: z.map((r) => r.map((v) => (v == null ? "" : `${v > 0 ? "+" : ""}${fmt.num(v)}`))), texttemplate: "%{text}",
    hovertemplate: "%{y}<br>%{x}: %{text} pp<extra></extra>", colorbar: { title: "pp", ticksuffix: "" },
  }], { margin: { l: 280, r: 20, t: 10, b: 60 }, yaxis: { autorange: "reversed" } });
}

export async function init() {
  [P, S, X, A] = await Promise.all([load("profiles.json"), load("profiles_stratified.json"), load("extremes.json"), load("archetypes.json")]);
  if (P?.elections && Object.keys(P.elections).length) bindProfiles();
  else {
    document.getElementById("pf-status").innerHTML = notice("Los perfiles todavía no se han calculado.", "empty");
    empty("chart-perfil", "Sin datos");
    empty("chart-perfil-heat", "Sin datos");
  }
  if (X) bindExtremes(); else empty("chart-extremos", "Sin datos de secciones extremas.");
  if (A) bindArchetypes(); else empty("chart-arch", "Sin datos de arquetipos.");
}
