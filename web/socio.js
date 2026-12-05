// Pestana "Que influye en el voto": factores (SHAP + WLS), tramos de poblacion, Congreso frente a Senado y buscador de mesas.
import {
  ELECTIONS, LABEL, isNarrow, load, plot, fmt, esc, notice, empty, options, table, tableToggle, howTo, pills, compareBars, onOpen,
  color, pname, fmtVar, VAR_LABELS, rgba, setPill, state,
} from "./common.js";

let SH = null;
let SP = null;
const ui = { decE: null, decVar: null, target: null, tYear: null, tParty: null, splitE: null, mesaE: null };
const UP = "#15803d";
const DOWN = "#c0262d";

const featLabel = (f) => VAR_LABELS[f] || SH?.feature_labels?.[f] || f;
// Objetivos del backend: "PP_2026", "PARTICIPACION_2023" o "delta_VOX".
function parseTarget(t) {
  const d = /^delta_(.+)$/i.exec(t);
  if (d) return { party: d[1].toUpperCase(), year: "delta" };
  const m = /^(.+)_(\d{4})$/.exec(t);
  return m ? { party: m[1].toUpperCase(), year: m[2] } : { party: t.toUpperCase(), year: "otro" };
}
const isPart = (p) => p === "PARTICIPACION";

// ---------------------------------------------------------------- Factores
function renderShap() {
  const t = SH.targets.find((x) => x.target === ui.target);
  const { party, year } = parseTarget(t.target);
  const what = isPart(party) ? "la participación" : `el voto a ${pname(party)}`;
  document.getElementById("shap-title").textContent = year === "delta"
    ? `Qué rasgos de un barrio van con una subida o una bajada de ${what} entre 2023 y 2026`
    : `Qué rasgos de un barrio suben o bajan ${what}${year !== "otro" ? ` en ${year}` : ""}`;
  const imp = [...(t.hgb?.importance || [])].filter((r) => r.mean_abs_shap != null)
    .sort((a, b) => b.mean_abs_shap - a.mean_abs_shap).slice(0, 10);
  if (imp.length) {
    const sign = (d) => (d == null ? 1 : Math.sign(d) || 1);
    const node = document.getElementById("chart-shap");
    node.style.height = `${Math.max(300, imp.length * 40 + 60)}px`;
    plot(node, [{
      type: "bar", orientation: "h", y: imp.map((r) => featLabel(r.feature)), x: imp.map((r) => r.mean_abs_shap * sign(r.direction)),
      marker: { color: imp.map((r) => (r.direction == null ? "#9e9e9e" : r.direction >= 0 ? UP : DOWN)) },
      text: imp.map((r) => (r.direction == null ? "" : r.direction >= 0 ? "sube" : "baja")), textposition: isNarrow(node) ? "none" : "outside", cliponaxis: false,
      customdata: imp.map((r) => [fmt.num(r.mean_abs_shap, 1), r.direction == null ? "no está claro si sube o baja" : r.direction >= 0 ? "Cuanto más alto, más voto" : "Cuanto más alto, menos voto"]),
      hovertemplate: "%{y}<br>%{customdata[1]}<br>Mueve el voto unos %{customdata[0]} puntos de media<extra></extra>",
    }], { showlegend: false, xaxis: { title: isNarrow(node) ? "← baja · sube →" : "← baja el voto · sube el voto →", zeroline: true, zerolinewidth: 2, showticklabels: false },
      yaxis: { autorange: "reversed", automargin: true }, margin: { l: 10, r: 50, t: 10, b: 50 } });
  } else empty("chart-shap", "Sin datos de factores para esta opción.");

  const wls = t.wls;
  document.getElementById("shap-how").innerHTML = `<details class="how" id="shap-how-d"><summary>¿Cómo se calcula esto?</summary><div class="how-body">
    <p>Un modelo de aprendizaje automático (gradient boosting) aprende a predecir el voto de cada barrio a partir de sus rasgos. Después medimos cuánto pesa cada rasgo en esa predicción con valores SHAP: la longitud de la barra es el efecto medio en puntos; el color dice si, en general, cuanto más alto es el rasgo más voto hay (verde) o menos (rojo).</p>
    ${t.hgb ? `<p>Acierto del modelo en datos que no vio al entrenar: R² = ${fmt.num(t.hgb.cv_r2, 2)} (${esc(t.hgb.cv)}, ${fmt.int(t.hgb.n_units)} zonas).</p>` : ""}
    ${wls ? `<p>Como contraste, una regresión lineal ponderada (WLS) que compara barrios de la misma comunidad. Barras atenuadas: efecto no significativo (p ≥ 0,05). R² = ${fmt.num(wls.r2, 2)}, ${fmt.int(wls.n_units)} zonas. Controles: ${esc(wls.controls)}.</p>
      <div id="chart-wls" class="chart"></div>` : ""}
    <p>Que un rasgo vaya de la mano de un voto no prueba que lo cause.</p></div></details>`;
  if (wls?.coefs?.length) {
    onOpen("shap-how-d", () => {
      const c = [...wls.coefs].sort((a, b) => Math.abs(b.coef_std ?? 0) - Math.abs(a.coef_std ?? 0)).slice(0, 12);
      const node = document.getElementById("chart-wls");
      node.style.height = `${Math.max(280, c.length * 30 + 60)}px`;
      plot(node, [{
        type: "bar", orientation: "h", y: c.map((r) => featLabel(r.feature)), x: c.map((r) => r.coef_std),
        marker: { color: c.map((r) => rgba(r.coef_std >= 0 ? UP : DOWN, r.p_value != null && r.p_value < 0.05 ? 0.95 : 0.3)) },
        customdata: c.map((r) => [r.p_value == null ? "—" : r.p_value < 0.001 ? "< 0,001" : fmt.num(r.p_value, 3)]),
        hovertemplate: "%{y}<br>%{x:.2f} puntos por desviación típica<br>p-valor: %{customdata[0]}<extra></extra>",
      }], { showlegend: false, xaxis: { title: "puntos por desviación típica", zeroline: true }, yaxis: { autorange: "reversed", automargin: true },
        margin: { l: 10, r: 20, t: 10, b: 50 } });
    });
  }
}

function bindShap() {
  if (!SH.targets?.length) {
    empty("chart-shap", "Los factores todavía no se han calculado.");
    return;
  }
  const parsed = SH.targets.map((t) => ({ t: t.target, ...parseTarget(t.target) }));
  const years = [...new Set(parsed.map((x) => x.year))].sort((a, b) => (a === "delta") - (b === "delta") || a.localeCompare(b));
  const yearName = (y) => (y === "delta" ? "Cambio de 2023 a 2026" : y === "otro" ? "Otros" : y);
  ui.tYear = years.filter((y) => y !== "delta").pop() || years[0];
  const fillParties = () => {
    const list = parsed.filter((x) => x.year === ui.tYear);
    if (!list.find((x) => x.party === ui.tParty)) ui.tParty = list[0]?.party;
    ui.target = list.find((x) => x.party === ui.tParty)?.t;
    pills("shap-target", list.map((x) => [x.party, pname(x.party), isPart(x.party) ? "#455a64" : color(x.party)]), ui.tParty,
      (v) => { ui.tParty = v; ui.target = list.find((x) => x.party === v).t; renderShap(); }, "Voto a");
  };
  pills("shap-year", years.map((y) => [y, yearName(y)]), ui.tYear, (v) => { ui.tYear = v; fillParties(); renderShap(); }, "Elección");
  fillParties();
  renderShap();
}

// ---------------------------------------------------------------- Tramos de poblacion
function renderDeciles() {
  const rows = SH.deciles?.[ui.decE]?.[ui.decVar];
  if (!rows?.length) {
    empty("chart-deciles", "Sin datos para este rasgo.");
    document.getElementById("dec-table").innerHTML = "";
    return;
  }
  const label = VAR_LABELS[ui.decVar] || ui.decVar;
  document.getElementById("dec-title").textContent = `Voto según «${label}» · ${LABEL[ui.decE]}`;
  const all = Object.keys(rows[0].results);
  const parties = all.filter((p) => !isPart(p) && Math.max(...rows.map((r) => r.results[p] ?? 0)) >= 1);
  const x = rows.map((r) => r.decile);
  const narrow = isNarrow("chart-deciles");
  const xaxis = { title: narrow ? "" : `Tramo: 1 = el 10 % con menos ${label.toLowerCase()} · 10 = el 10 % con más`, tickmode: "array", tickvals: x, ticktext: x.map(String) };
  // Lineas rectas entre tramos: una curva suavizada inventaria valores que no estan en los datos.
  const line = (p) => ({
    type: "scatter", mode: "lines+markers", name: pname(p), x, y: rows.map((r) => r.results[p]),
    line: { color: color(p), width: 2.5 }, marker: { size: 7, line: { color: "#fff", width: 1 } },
    hovertemplate: `${esc(pname(p))}: %{y:.1f} %<extra></extra>`,
  });
  plot("chart-deciles", parties.map(line), {
    xaxis, yaxis: { title: narrow ? "" : "% de voto", ticksuffix: " %", rangemode: "tozero" }, hovermode: "x unified",
    margin: { l: narrow ? 48 : 60, r: narrow ? 8 : 20, t: 10, b: narrow ? 30 : 60 }, legend: { orientation: "h", y: narrow ? -0.12 : -0.22 },
  });
  // La participacion va en su propio grafico: en el mismo, con otra escala, se leeria mal.
  const partNode = document.getElementById("chart-deciles-part");
  const hasPart = all.includes("PARTICIPACION");
  partNode.hidden = !hasPart;
  partNode.previousElementSibling.hidden = !hasPart;
  if (hasPart) {
    plot(partNode, [{ ...line("PARTICIPACION"), line: { color: "#455a64", width: 2.5 }, name: "Participación" }], {
      xaxis: { ...xaxis, title: "" }, yaxis: { ticksuffix: " %" }, showlegend: false, margin: { l: narrow ? 48 : 60, r: narrow ? 8 : 20, t: 10, b: 30 },
    });
  }
  document.getElementById("dec-range").textContent = `Tramo 1: el 10 % de los votantes que vive en barrios con menos ${label.toLowerCase()}; tramo ${rows.length}: el 10 % con más. El tramo 1 va de ${fmtVar(ui.decVar, rows[0].var_min)} a ${fmtVar(ui.decVar, rows[0].var_max)};`
    + ` el tramo ${rows.length}, de ${fmtVar(ui.decVar, rows[rows.length - 1].var_min)} a ${fmtVar(ui.decVar, rows[rows.length - 1].var_max)}.`;
  const cols = hasPart ? [...parties, "PARTICIPACION"] : parties;
  document.getElementById("dec-table").innerHTML = tableToggle(table(["Tramo", "Desde", "Hasta", ...cols.map((p) => esc(pname(p)))],
    rows.map((r) => [r.decile, fmtVar(ui.decVar, r.var_min), fmtVar(ui.decVar, r.var_max), ...cols.map((p) => fmt.pct(r.results[p]))])));
}

function bindDeciles() {
  const els = ELECTIONS.filter((e) => SH.deciles?.[e]);
  if (!els.length) {
    empty("chart-deciles", "Los tramos todavía no se han calculado.");
    return;
  }
  ui.decE = els[els.length - 1];
  const vars = () => Object.keys(SH.deciles[ui.decE]);
  ui.decVar = vars().includes("renta_neta_media_persona") ? "renta_neta_media_persona" : vars()[0];
  const vSel = document.getElementById("dec-var");
  const fillVars = () => {
    if (!vars().includes(ui.decVar)) ui.decVar = vars()[0];
    vSel.innerHTML = options(vars().map((v) => [v, VAR_LABELS[v] || v]), ui.decVar);
  };
  pills("dec-election", els.map((e) => [e, LABEL[e]]), ui.decE, (v) => { ui.decE = v; fillVars(); renderDeciles(); }, "Elección");
  vSel.onchange = () => { ui.decVar = vSel.value; renderDeciles(); };
  fillVars();
  renderDeciles();
}

// ---------------------------------------------------------------- Congreso frente a Senado
function renderSplit() {
  const el = SP.elections[ui.splitE];
  const parties = SP.parties;
  const n = el.national;
  if (n) {
    compareBars("chart-split", parties.map((p, i) => ({ party: p, a: n.con_pct?.[i], b: n.sen_pct?.[i] })), ["Congreso", "Senado"]);
    document.getElementById("split-index").innerHTML = `Diferencia total entre las dos papeletas: <strong>${fmt.num(n.split_index)} puntos</strong>. Sería 0 si todo el mundo votara igual en ambas.`;
  } else empty("chart-split", "Sin comparación nacional.");
  const provs = Object.entries(el.provincias || {}).sort((a, b) => (b[1].split_index ?? 0) - (a[1].split_index ?? 0));
  const big = (d) => {
    const i = d.reduce((m, v, k) => (Math.abs(v ?? 0) > Math.abs(d[m] ?? 0) ? k : m), 0);
    return d[i] == null ? "—" : `${esc(pname(parties[i]))}: ${fmt.pp(d[i])} en el Senado`;
  };
  document.getElementById("tabla-split").innerHTML = provs.length
    ? tableToggle(table(["Provincia", "Diferencia total (puntos)", "Mayor diferencia"], provs.map(([c, r]) => [esc(r.name || c), fmt.num(r.split_index), big(r.diff_pp || [])])),
      "Ver todas las provincias")
    : "";
}

function bindSplit() {
  const els = ELECTIONS.filter((e) => SP?.elections?.[e]);
  if (!els.length) {
    document.getElementById("split-status").innerHTML = notice("Los resultados del Senado todavía no están publicados.", "empty");
    empty("chart-split", "Sin datos");
    return;
  }
  ui.splitE = els[els.length - 1];
  pills("split-election", els.map((e) => [e, LABEL[e]]), ui.splitE, (v) => { ui.splitE = v; renderSplit(); }, "Elección");
  renderSplit();
}

// ---------------------------------------------------------------- Mesas
let mesaFile = null;
const MESA_HINT = `<div class="notice notice-empty">Elige una provincia para ver sus mesas una a una.</div>`;
const MAX_ROWS = 400;

function renderMesas() {
  const out = document.getElementById("tabla-mesas");
  const st = document.getElementById("mesa-status");
  if (!mesaFile) return;
  const el = mesaFile.elections?.[ui.mesaE];
  if (!el) {
    st.innerHTML = notice(`No hay mesas de ${LABEL[ui.mesaE]} en esta provincia todavía. Las del 29N se publican con el escrutinio definitivo.`, "empty");
    out.innerHTML = "";
    return;
  }
  const cols = mesaFile.columns;
  const ix = Object.fromEntries(cols.map((c, i) => [c, i]));
  // Solo partidos con algun voto en estas mesas: evita columnas enteras a 0 %.
  const vc = mesaFile.vote_columns.filter((p) => ix[p] != null && el.rows.some((r) => (r[ix[p]] || 0) > 0));
  const q = document.getElementById("mesa-filter").value.trim().toUpperCase();
  const onlyAnom = document.getElementById("mesa-anom").checked;
  const rows = el.rows.filter((r) => (!q || String(r[ix.mesa_code]).toUpperCase().startsWith(q) || String(r[ix.cusec]).startsWith(q)) && (!onlyAnom || r[ix.anomaly]));
  st.innerHTML = `<p class="meta-line"><strong>${fmt.int(el.n_mesas)}</strong> mesas · <strong>${fmt.int(el.n_anomalias)}</strong> con un resultado inusual`
    + ` · mostrando ${fmt.int(Math.min(rows.length, MAX_ROWS))} de ${fmt.int(rows.length)}</p>`;
  const head = ["Mesa", "Barrio", "Censo", "Votantes", "Participación", "En blanco", "Nulos", ...vc.map(pname), "¿Inusual?"];
  const body = rows.slice(0, MAX_ROWS).map((r) => {
    const val = r[ix.validos] || 0;
    const anom = r[ix.anomaly];
    const why = r[ix.z_metric] ? `${esc(pname(r[ix.z_metric]))} ${r[ix.z_signed] >= 0 ? "muy por encima" : "muy por debajo"} de su barrio` : "";
    let flag = anom ? `⚠️ ${why || "sí"}` : "—";
    if (anom && ix.anomaly_ambiguous != null && r[ix.anomaly_ambiguous]) flag += ' <span class="badge badge-prov" title="El barrio solo tiene dos mesas: no se puede saber cuál de las dos se sale de lo normal">dudosa</span>';
    const cells = [
      `<strong>${esc(r[ix.mesa_code])}</strong>`, esc(r[ix.cusec]), fmt.int(r[ix.censo]), fmt.int(r[ix.votantes]),
      fmt.pct(r[ix.censo] ? (100 * r[ix.votantes]) / r[ix.censo] : null), fmt.int(r[ix.blancos]), fmt.int(r[ix.nulos]),
      ...vc.map((p) => `<span title="${fmt.int(r[ix[p]])} votos">${val ? fmt.pct((100 * r[ix[p]]) / val) : "—"}</span>`),
      `<span title="${r[ix.z_global] == null ? "" : `Grado de rareza: ${fmt.num(r[ix.z_global], 1)}`}">${flag}</span>`,
    ];
    return `<tr${anom ? ' class="anomaly"' : ""}>${cells.map((c) => `<td>${c}</td>`).join("")}</tr>`;
  });
  out.innerHTML = `<article class="card"><div class="table-wrap"><table><thead><tr>${head.map((h) => `<th>${esc(h)}</th>`).join("")}</tr></thead><tbody>${body.join("")}</tbody></table></div>`
    + `<p class="footnote">Voto a cada partido en % de los votos válidos. Pasa el ratón para ver el número de votos.</p>`
    + howTo(`<p>${esc(mesaFile.warning || "")}</p><p>Comparamos cada mesa con las demás de su barrio. Marcamos como inusual la que se aleja mucho (regla: ${esc(mesaFile.anomaly_rule || "—")}, en desviaciones típicas). Es una rareza estadística, no un indicio de fraude.</p>`)
    + `</article>`;
}

async function loadMesaProv(prov) {
  const st = document.getElementById("mesa-status");
  mesaFile = null;
  document.getElementById("tabla-mesas").innerHTML = "";
  if (!prov) {
    st.innerHTML = MESA_HINT;
    return;
  }
  st.innerHTML = `<p class="loading">Cargando mesas…</p>`;
  mesaFile = await load(`mesas/${prov}.json`);
  if (!mesaFile) {
    st.innerHTML = notice("Las mesas de esta provincia todavía no están publicadas.", "empty");
    return;
  }
  let note = "";
  if (!mesaFile.elections?.[ui.mesaE]) {
    const avail = ELECTIONS.filter((e) => mesaFile.elections?.[e]);
    if (avail.length) {
      if (ui.mesaE === ELECTIONS[ELECTIONS.length - 1]) note = notice(`El ${LABEL[ui.mesaE]} aún no tiene resultados mesa a mesa: mostrando ${LABEL[avail[avail.length - 1]]}.`, "info");
      ui.mesaE = avail[avail.length - 1];
      setPill("mesa-election", ui.mesaE);
    }
  }
  renderMesas();
  if (note) document.getElementById("mesa-status").insertAdjacentHTML("afterbegin", note);
}

async function bindMesas() {
  const [idx, provMap] = await Promise.all([load("mesas/index.json"), load("map_provincias.json")]);
  const st = document.getElementById("mesa-status");
  const mesasMeta = state.manifest?.territorial?.mesas?.elections;
  ui.mesaE = Array.isArray(mesasMeta) && mesasMeta.includes(ELECTIONS[1]) ? ELECTIONS[1] : ELECTIONS[0];
  pills("mesa-election", ELECTIONS.map((e) => [e, LABEL[e]]), ui.mesaE, (v) => { ui.mesaE = v; renderMesas(); }, "Elección");
  if (!idx?.provincias?.length) {
    st.innerHTML = notice("El resultado mesa a mesa todavía no está publicado.", "empty");
    return;
  }
  const name = (c) => provMap?.features?.[c]?.name || c;
  const sel = document.getElementById("mesa-prov");
  sel.innerHTML = `<option value="">Elige provincia…</option>` + options(idx.provincias.map((c) => [c, name(c)]).sort((a, b) => a[1].localeCompare(b[1], "es")), "");
  sel.onchange = () => loadMesaProv(sel.value);
  st.innerHTML = MESA_HINT;
  let t = null;
  document.getElementById("mesa-filter").oninput = () => { clearTimeout(t); t = setTimeout(renderMesas, 200); };
  document.getElementById("mesa-anom").onchange = renderMesas;
}

export async function init() {
  [SH, SP] = await Promise.all([load("shap.json"), load("split_ticket.json")]);
  if (SH) {
    bindShap();
    bindDeciles();
  } else {
    empty("chart-shap", "Los datos de población todavía no están publicados.");
    empty("chart-deciles", "Sin datos");
  }
  if (SP) bindSplit();
  else {
    document.getElementById("split-status").innerHTML = notice("La comparación con el Senado todavía no está publicada.", "empty");
    empty("chart-split", "Sin datos");
  }
  await bindMesas();
}
