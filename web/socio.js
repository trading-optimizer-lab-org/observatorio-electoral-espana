// Pestana 5: deciles socioeconomicos, SHAP + WLS, voto dividido Congreso/Senado y buscador de mesas.
import {
  ELECTIONS, LABEL, load, plot, fmt, esc, notice, empty, options, table, color, pname, fmtVar, VAR_LABELS, rgba,
} from "./common.js";

let SH = null;
let SP = null;
const ui = { decE: null, decVar: null, target: null, splitE: null, mesaProv: "", mesaE: null };

// ---------------------------------------------------------------- Deciles
function renderDeciles() {
  const rows = SH.deciles?.[ui.decE]?.[ui.decVar];
  if (!rows?.length) {
    empty("chart-deciles", "Sin datos para esta variable.");
    return;
  }
  const label = VAR_LABELS[ui.decVar] || ui.decVar;
  document.getElementById("dec-title").textContent = `Voto por decil de «${label}» · ${LABEL[ui.decE]}`;
  const parties = Object.keys(rows[0].results);
  const x = rows.map((r) => `D${r.decile}`);
  const data = parties.map((p) => ({
    type: "scatter", mode: "lines+markers", name: pname(p), x, y: rows.map((r) => r.results[p]),
    line: { color: color(p), width: p === "PARTICIPACION" ? 2 : 2.5, dash: p === "PARTICIPACION" ? "dot" : "solid" },
    marker: { size: 6 }, yaxis: p === "PARTICIPACION" ? "y2" : "y",
    customdata: rows.map((r) => [fmtVar(ui.decVar, r.var_min), fmtVar(ui.decVar, r.var_max), fmt.int(r.n_units)]),
    hovertemplate: `${pname(p)}: %{y:.1f} %<br>Decil %{x}: %{customdata[0]} – %{customdata[1]}<br>%{customdata[2]} unidades<extra></extra>`,
  }));
  plot("chart-deciles", data, {
    xaxis: { title: "Decil de electorado (1 = valor más bajo)" }, yaxis: { title: "% válidos", ticksuffix: " %" },
    yaxis2: { title: "Participación", overlaying: "y", side: "right", ticksuffix: " %", showgrid: false }, hovermode: "x unified",
    margin: { l: 60, r: 60, t: 10, b: 60 },
  });
  document.getElementById("dec-range").textContent = `Rango: D1 ${fmtVar(ui.decVar, rows[0].var_min)} – ${fmtVar(ui.decVar, rows[0].var_max)}`
    + ` · D${rows.length} ${fmtVar(ui.decVar, rows[rows.length - 1].var_min)} – ${fmtVar(ui.decVar, rows[rows.length - 1].var_max)}. Cada decil reúne el 10 % del electorado.`;
}

function bindDeciles() {
  const els = ELECTIONS.filter((e) => SH.deciles?.[e]);
  if (!els.length) {
    empty("chart-deciles", "Los deciles todavía no se han calculado.");
    return;
  }
  ui.decE = els[els.length - 1];
  const vars = () => Object.keys(SH.deciles[ui.decE]);
  ui.decVar = vars().includes("renta_neta_media_persona") ? "renta_neta_media_persona" : vars()[0];
  const eSel = document.getElementById("dec-election");
  const vSel = document.getElementById("dec-var");
  const fillVars = () => {
    if (!vars().includes(ui.decVar)) ui.decVar = vars()[0];
    vSel.innerHTML = options(vars().map((v) => [v, VAR_LABELS[v] || v]), ui.decVar);
  };
  eSel.innerHTML = options(els.map((e) => [e, LABEL[e]]), ui.decE);
  eSel.onchange = () => { ui.decE = eSel.value; fillVars(); renderDeciles(); };
  vSel.onchange = () => { ui.decVar = vSel.value; renderDeciles(); };
  fillVars();
  renderDeciles();
}

// ---------------------------------------------------------------- SHAP + WLS
function renderShap() {
  const t = SH.targets.find((x) => x.target === ui.target);
  const lab = (f) => SH.feature_labels?.[f] || VAR_LABELS[f] || f;
  const meta = [];
  if (t.hgb) meta.push(`Gradient boosting: R² validación cruzada ${fmt.num(t.hgb.cv_r2, 3)} (${esc(t.hgb.cv)}, ${fmt.int(t.hgb.n_units)} unidades, SHAP sobre ${fmt.int(t.hgb.n_shap)})`);
  if (t.wls) meta.push(`WLS: R² ${fmt.num(t.wls.r2, 3)} · ${fmt.int(t.wls.n_units)} unidades · controles: ${esc(t.wls.controls)}`);
  document.getElementById("shap-meta").innerHTML = meta.join("<br>");
  if (t.hgb?.importance?.length) {
    const imp = [...t.hgb.importance].sort((a, b) => (a.mean_abs_shap ?? 0) - (b.mean_abs_shap ?? 0));
    const sign = (d) => (d == null ? 1 : Math.sign(d) || 1);
    plot("chart-shap", [{
      type: "bar", orientation: "h", y: imp.map((r) => lab(r.feature)), x: imp.map((r) => (r.mean_abs_shap ?? 0) * sign(r.direction)),
      marker: { color: imp.map((r) => (r.direction == null ? "#9e9e9e" : r.direction >= 0 ? "#2166ac" : "#b2182b")) },
      customdata: imp.map((r) => [fmt.num(r.mean_abs_shap, 3), r.direction == null ? "—" : fmt.num(r.direction, 2)]),
      hovertemplate: "%{y}<br>|SHAP| medio: %{customdata[0]} pp<br>Dirección (correlación): %{customdata[1]}<extra></extra>",
    }], { margin: { l: 210, r: 20, t: 10, b: 50 }, xaxis: { title: "Impacto medio con signo (pp)", zeroline: true } });
  } else empty("chart-shap", "Sin modelo SHAP para este objetivo.");
  if (t.wls?.coefs?.length) {
    const c = [...t.wls.coefs].sort((a, b) => Math.abs(a.coef_std ?? 0) - Math.abs(b.coef_std ?? 0));
    plot("chart-wls", [{
      type: "bar", orientation: "h", y: c.map((r) => lab(r.feature)), x: c.map((r) => r.coef_std),
      marker: { color: c.map((r) => rgba(r.coef_std >= 0 ? "#2166ac" : "#b2182b", r.p_value != null && r.p_value < 0.05 ? 0.95 : 0.3)) },
      customdata: c.map((r) => [r.p_value == null ? "—" : r.p_value < 0.001 ? "< 0,001" : fmt.num(r.p_value, 3)]),
      hovertemplate: "%{y}<br>Coeficiente: %{x:.2f} pp por desviación típica<br>p-valor: %{customdata[0]}<extra></extra>",
    }], { margin: { l: 210, r: 20, t: 10, b: 50 }, xaxis: { title: "pp por desviación típica", zeroline: true } });
  } else empty("chart-wls", "Sin regresión WLS para este objetivo.");
}

function bindShap() {
  if (!SH.targets?.length) {
    empty("chart-shap", "Los modelos todavía no se han calculado.");
    empty("chart-wls", "Sin datos");
    return;
  }
  ui.target = SH.targets[0].target;
  const sel = document.getElementById("shap-target");
  sel.innerHTML = options(SH.targets.map((t) => [t.target, t.label || pname(t.target)]), ui.target);
  sel.onchange = () => { ui.target = sel.value; renderShap(); };
  renderShap();
}

// ---------------------------------------------------------------- Voto dividido
function renderSplit() {
  const el = SP.elections[ui.splitE];
  const parties = SP.parties;
  const n = el.national;
  if (n) {
    const x = parties.map(pname);
    plot("chart-split", [
      { type: "bar", name: "Congreso", x, y: n.con_pct, marker: { color: parties.map(color), opacity: 0.45 }, hovertemplate: "%{x} Congreso: %{y:.2f} %<extra></extra>" },
      { type: "bar", name: "Senado", x, y: n.sen_pct, marker: { color: parties.map(color) }, hovertemplate: "%{x} Senado: %{y:.2f} %<extra></extra>" },
    ], { barmode: "group", yaxis: { ticksuffix: " %" } });
    document.getElementById("split-index").innerHTML = `Índice de voto dividido nacional: <strong>${fmt.num(n.split_index, 2)} puntos</strong> (0 = mismo reparto en ambas cámaras).`;
  } else empty("chart-split", "Sin comparación nacional.");
  const provs = Object.entries(el.provincias || {}).sort((a, b) => (b[1].split_index ?? 0) - (a[1].split_index ?? 0));
  const big = (d) => {
    const i = d.reduce((m, v, k) => (Math.abs(v ?? 0) > Math.abs(d[m] ?? 0) ? k : m), 0);
    return d[i] == null ? "—" : `${esc(pname(parties[i]))} ${fmt.pp(d[i])}`;
  };
  document.getElementById("tabla-split").innerHTML = provs.length
    ? table(["Provincia", "Índice", "Mayor diferencia (Senado − Congreso)"], provs.map(([c, r]) => [esc(r.name || c), fmt.num(r.split_index, 2), big(r.diff_pp || [])]))
    : notice("Sin datos por provincia.", "empty");
}

function bindSplit() {
  const els = ELECTIONS.filter((e) => SP?.elections?.[e]);
  if (!els.length) {
    document.getElementById("split-status").innerHTML = notice("El voto dividido requiere resultados del Senado comparables; aún no están publicados.", "empty");
    return;
  }
  ui.splitE = els[els.length - 1];
  const sel = document.getElementById("split-election");
  sel.innerHTML = options(els.map((e) => [e, LABEL[e]]), ui.splitE);
  sel.onchange = () => { ui.splitE = sel.value; renderSplit(); };
  document.getElementById("split-status").innerHTML = SP.method ? `<p class="hint">${esc(SP.method)}</p>` : "";
  renderSplit();
}

// ---------------------------------------------------------------- Mesas
let mesaFile = null;
const MAX_ROWS = 400;

function renderMesas() {
  const out = document.getElementById("tabla-mesas");
  const st = document.getElementById("mesa-status");
  if (!mesaFile) return;
  const el = mesaFile.elections?.[ui.mesaE];
  if (!el) {
    st.innerHTML = notice(`No hay mesas de ${LABEL[ui.mesaE]} en esta provincia todavía (las mesas del 29N se publican con el escrutinio definitivo).`, "empty");
    out.innerHTML = "";
    return;
  }
  const cols = mesaFile.columns;
  const ix = Object.fromEntries(cols.map((c, i) => [c, i]));
  const vc = mesaFile.vote_columns;
  const q = document.getElementById("mesa-filter").value.trim().toUpperCase();
  const onlyAnom = document.getElementById("mesa-anom").checked;
  const rows = el.rows.filter((r) => (!q || String(r[ix.mesa_code]).toUpperCase().startsWith(q) || String(r[ix.cusec]).startsWith(q)) && (!onlyAnom || r[ix.anomaly]));
  st.innerHTML = `<p class="meta-line">${fmt.int(el.n_mesas)} mesas · ${fmt.int(el.n_anomalias)} anomalías estadísticas · mostrando ${fmt.int(Math.min(rows.length, MAX_ROWS))} de ${fmt.int(rows.length)}</p>`
    + notice(`${esc(mesaFile.warning)} Regla: ${esc(mesaFile.anomaly_rule)}.`, "info");
  const head = ["Mesa", "Sección", "Censo", "Votantes", "Part.", "Blancos", "Nulos", ...vc.map(pname), "z global", "Métrica más desviada"];
  const body = rows.slice(0, MAX_ROWS).map((r) => {
    const val = r[ix.validos] || 0;
    const anom = r[ix.anomaly];
    const cells = [
      `${anom ? "⚠️ " : ""}<strong>${esc(r[ix.mesa_code])}</strong>`, esc(r[ix.cusec]), fmt.int(r[ix.censo]), fmt.int(r[ix.votantes]),
      fmt.pct(r[ix.censo] ? (100 * r[ix.votantes]) / r[ix.censo] : null), fmt.int(r[ix.blancos]), fmt.int(r[ix.nulos]),
      ...vc.map((p) => `<span title="${fmt.int(r[ix[p]])} votos">${val ? fmt.num((100 * r[ix[p]]) / val) : "—"}</span>`),
      r[ix.z_global] == null ? "—" : fmt.num(r[ix.z_global], 2),
      r[ix.z_metric] ? `${esc(pname(r[ix.z_metric]))} (${fmt.num(r[ix.z_signed], 1)} σ)` : "—",
    ];
    if (ix.anomaly_ambiguous != null && r[ix.anomaly_ambiguous]) cells[0] += ' <span class="badge badge-prov" title="La sección solo tiene dos mesas: no se puede saber cuál de las dos se desvía">ambigua</span>';
    return `<tr${anom ? ' class="anomaly"' : ""}>${cells.map((c) => `<td>${c}</td>`).join("")}</tr>`;
  });
  out.innerHTML = `<div class="table-wrap"><table><thead><tr>${head.map((h) => `<th>${esc(h)}</th>`).join("")}</tr></thead><tbody>${body.join("")}</tbody></table></div>`;
  out.insertAdjacentHTML("afterbegin", `<p class="footnote">Votos de partido en % sobre válidos; pasa el ratón para ver el número de votos.</p>`);
}

async function loadMesaProv(prov) {
  const st = document.getElementById("mesa-status");
  mesaFile = null;
  document.getElementById("tabla-mesas").innerHTML = "";
  if (!prov) {
    st.innerHTML = "";
    return;
  }
  st.innerHTML = `<p class="loading">Cargando mesas…</p>`;
  mesaFile = await load(`mesas/${prov}.json`);
  if (!mesaFile) {
    st.innerHTML = notice("Las mesas de esta provincia todavía no están publicadas.", "empty");
    return;
  }
  const els = ELECTIONS.filter((e) => mesaFile.elections?.[e]);
  if (!els.includes(ui.mesaE)) ui.mesaE = els[els.length - 1] || ELECTIONS[1];
  document.getElementById("mesa-election").value = ui.mesaE;
  renderMesas();
}

async function bindMesas() {
  const [idx, provMap] = await Promise.all([load("mesas/index.json"), load("map_provincias.json")]);
  const st = document.getElementById("mesa-status");
  const eSel = document.getElementById("mesa-election");
  ui.mesaE = ELECTIONS[1];
  eSel.innerHTML = options(ELECTIONS.map((e) => [e, LABEL[e]]), ui.mesaE);
  if (!idx?.provincias?.length) {
    st.innerHTML = notice("El escrutinio por mesa todavía no está publicado.", "empty");
    return;
  }
  const name = (c) => provMap?.features?.[c]?.name || c;
  const sel = document.getElementById("mesa-prov");
  sel.innerHTML = `<option value="">Elige provincia…</option>` + options(idx.provincias.map((c) => [c, `${name(c)} (${c})`]).sort((a, b) => a[1].localeCompare(b[1], "es")), "");
  sel.onchange = () => loadMesaProv(sel.value);
  eSel.onchange = () => { ui.mesaE = eSel.value; renderMesas(); };
  let t = null;
  document.getElementById("mesa-filter").oninput = () => { clearTimeout(t); t = setTimeout(renderMesas, 200); };
  document.getElementById("mesa-anom").onchange = renderMesas;
}

export async function init() {
  [SH, SP] = await Promise.all([load("shap.json"), load("split_ticket.json")]);
  if (SH) {
    bindDeciles();
    bindShap();
  } else {
    empty("chart-deciles", "Datos socioeconómicos aún no publicados.");
    empty("chart-shap", "Sin datos");
    empty("chart-wls", "Sin datos");
  }
  if (SP) bindSplit();
  else document.getElementById("split-status").innerHTML = notice("El voto dividido aún no está publicado.", "empty");
  await bindMesas();
}
