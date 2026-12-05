// Pestana "De donde vienen los votos": flujos 2023 -> 2026, fidelidad, detalle por partido y territorios que mas cambian.
import { isNarrow, load, plot, fmt, esc, statusBadge, unitLabel, notice, empty, table, tableToggle, howTo, pills, color, pname, rgba } from "./common.js";

let T = null;
const ui = { party: null, mode: "origin", level: "provincias", tcParty: null };

const rangeTxt = (r, unit = " %") => (r ? `${fmt.num(r[0])} – ${fmt.num(r[1])}${unit}` : "—");
const rangeInt = (r) => (r ? `${fmt.int(r[0])} – ${fmt.int(r[1])}` : "—");

function renderSankey() {
  const nodes = T.nodes;
  // Los movimientos minimos (menos del 0,1 % del censo) solo anaden ruido al dibujo: se dejan para la tabla de cada partido.
  const total = T.links.reduce((t, l) => t + l.value, 0);
  const links = T.links.filter((l) => l.value >= total * 0.001);
  const hidden = T.links.length - links.length;
  document.getElementById("tr-sankey-note").textContent = hidden
    ? `No se dibujan ${hidden} movimientos de menos de ${fmt.int(Math.round((total * 0.001) / 1000) * 1000)} votantes. Están en el detalle por partido, más abajo.` : "";
  const used = new Set(links.flatMap((l) => [l.source, l.target]));
  const year = (n) => (String(n.election || n.id || "").startsWith("2023") ? "2023" : "2026");
  plot("chart-sankey", [{
    type: "sankey", arrangement: "snap", valueformat: ",.0f",
    node: {
      label: nodes.map((n) => pname(n.party)), color: nodes.map((n, i) => (used.has(i) ? color(n.party) : "rgba(0,0,0,0)")),
      customdata: nodes.map((n) => year(n)), pad: 16, thickness: 18, line: { color: "#fff", width: 1 },
      hovertemplate: "%{label} (%{customdata})<br>%{value:,.0f} votantes<extra></extra>",
    },
    link: {
      source: links.map((l) => l.source), target: links.map((l) => l.target), value: links.map((l) => l.value),
      color: links.map((l) => rgba(color(nodes[l.source].party), 0.3)),
      customdata: links.map((l) => rangeInt(l.ci)),
      hovertemplate: "De %{source.label} (2023) a %{target.label} (2026)<br><b>%{value:,.0f} votantes</b><br>Margen de error: %{customdata}<extra></extra>",
    },
  }], { margin: { l: 10, r: 10, t: 10, b: 10 }, font: { size: 13, family: "Inter, system-ui, sans-serif" } });
}

// Barras de estimacion con su rango seguro detras, en color de partido.
function rangeBars(el, items, { textUnit = " %" } = {}) {
  const node = document.getElementById(el);
  const y = items.map((i) => i.label);
  const cols = items.map((i) => color(i.party));
  const custom = items.map((i) => [rangeTxt(i.ci), rangeTxt(i.dd)]);
  const hover = "%{y}: <b>%{x:.1f} %</b><br>Margen de error: %{customdata[0]}<br>Rango seguro: %{customdata[1]}<extra></extra>";
  const data = [];
  if (items.some((i) => i.dd)) {
    data.push({ type: "bar", orientation: "h", y, base: items.map((i) => (i.dd ? i.dd[0] : null)), width: 0.78,
      x: items.map((i) => (i.dd ? Math.max(i.dd[1] - i.dd[0], 0.3) : null)),
      marker: { color: cols.map((c) => rgba(c, 0.16)), line: { color: cols.map((c) => rgba(c, 0.45)), width: 1 } }, customdata: custom, hovertemplate: hover });
  }
  data.push({ type: "bar", orientation: "h", y, x: items.map((i) => i.v), width: 0.42, marker: { color: cols },
    text: items.map((i) => (i.v != null ? `${fmt.num(i.v, 0)}${textUnit}` : "")), textposition: "outside", cliponaxis: false, customdata: custom, hovertemplate: hover });
  node.style.height = `${Math.max(280, items.length * 40 + 60)}px`;
  plot(node, data, { barmode: "overlay", showlegend: false, xaxis: { ticksuffix: " %", rangemode: "tozero" },
    yaxis: { autorange: "reversed", automargin: true }, margin: { l: 10, r: 56, t: 10, b: 40 } });
}

function renderLoyalty() {
  const L = (T.loyalty || []).filter((l) => l.pct != null).sort((a, b) => b.pct - a.pct);
  if (!L.length) {
    empty("chart-fidelidad", "Sin datos de fidelidad.");
    return;
  }
  rangeBars("chart-fidelidad", L.map((l) => ({ party: l.party, label: pname(l.party), v: l.pct, ci: l.ci, dd: l.dd })));
}

function partyList() {
  const origin = ui.mode === "origin";
  const key = origin ? "origin" : "destination";
  const inFlows = new Set((T.flows || []).map((f) => f[key]));
  // Origen 2023: solo partidos presentes en 2023. Destino 2026: los de 2026 (incluye los nuevos).
  const declared = (origin ? T.origins : T.destinations) || T.categories;
  return declared ? declared.filter((p) => inFlows.has(p)) : [...inFlows];
}

function fillParties() {
  const list = partyList();
  if (!list.includes(ui.party)) ui.party = list.find((p) => p !== "ABSTENCION") || list[0];
  document.getElementById("tr-party-label").textContent = ui.mode === "origin" ? "Votantes de 2023 de" : "Votantes de 2026 de";
  pills("tr-origin", list.map((p) => [p, pname(p), color(p)]), ui.party, (v) => { ui.party = v; renderFlows(); }, "Partido");
}

function renderFlows() {
  const origin = ui.mode === "origin";
  const rows = (T.flows || []).filter((f) => (origin ? f.origin : f.destination) === ui.party);
  const who = ui.party === "ABSTENCION" ? "quienes no votaron" : `los votantes de ${pname(ui.party)}`;
  document.getElementById("tr-flow-title").textContent = origin
    ? `Qué hicieron en 2026 ${who} en 2023`
    : `De dónde vienen ${who} en 2026`;
  const key = origin ? ["pct_of_origin", "ci", "dd"] : ["pct_of_destination", "ci_dest", "dd_dest"];
  const sorted = [...rows].sort((a, b) => (b[key[0]] ?? 0) - (a[key[0]] ?? 0)).filter((f) => (f[key[0]] ?? 0) >= 0.5);
  if (!sorted.length) {
    empty("chart-flujos", "Sin flujos para este partido.");
    document.getElementById("tabla-flujos").innerHTML = "";
    return;
  }
  const other = (f) => (origin ? f.destination : f.origin);
  rangeBars("chart-flujos", sorted.map((f) => ({ party: other(f), label: pname(other(f)), v: f[key[0]], ci: f[key[1]], dd: f[key[2]] })));
  document.getElementById("tabla-flujos").innerHTML = tableToggle(table(
    [origin ? "Voto en 2026" : "Voto en 2023", "Votantes", "%", "Margen de error", "Rango seguro (mín–máx)"],
    [...rows].sort((a, b) => (b[key[0]] ?? 0) - (a[key[0]] ?? 0)).map((f) => [
      `<span class="sw" style="background:${color(other(f))}"></span>${esc(pname(other(f)))}`, fmt.int(f.votes), fmt.pct(f[key[0]]),
      rangeTxt(f[key[1]]), rangeTxt(f[key[2]])])));
}

function renderChanges() {
  const list = (T.top_changes?.[ui.level] || []).filter((r) => r.party === ui.tcParty && r.delta_pp != null)
    .sort((a, b) => Math.abs(b.delta_pp) - Math.abs(a.delta_pp));
  const isPart = ui.tcParty === "PARTICIPACION";
  document.getElementById("tc-title").textContent = isPart ? "Dónde más ha cambiado la participación" : `Dónde más ha cambiado el voto a ${pname(ui.tcParty)}`;
  if (!list.length) {
    empty("chart-cambios", "Sin datos comparables entre 2023 y 2026 a este nivel.");
    document.getElementById("tabla-cambios").innerHTML = "";
    return;
  }
  const top = list.slice(0, 15);
  const node = document.getElementById("chart-cambios");
  node.style.height = `${Math.max(300, top.length * 34 + 60)}px`;
  plot(node, [{
    type: "bar", orientation: "h", y: top.map((r) => r.name || r.code), x: top.map((r) => r.delta_pp),
    marker: { color: top.map((r) => (r.delta_pp >= 0 ? "#15803d" : "#c0262d")) },
    text: top.map((r) => fmt.signed1(r.delta_pp)), textposition: "outside", cliponaxis: false,
    customdata: top.map((r) => [fmt.pct(r.pct_2023), fmt.pct(r.pct_2026)]),
    hovertemplate: "%{y}<br>Del %{customdata[0]} al %{customdata[1]}<extra></extra>",
  }], { showlegend: false, xaxis: { title: isNarrow(node) ? "Cambio en puntos" : "Cambio en puntos (2026 menos 2023)", zeroline: true }, yaxis: { autorange: "reversed", automargin: true },
    margin: { l: 10, r: 50, t: 10, b: 50 } });
  const unit = isPart ? "Participación" : "Voto";
  document.getElementById("tabla-cambios").innerHTML = tableToggle(table(["Territorio", `${unit} 2023`, `${unit} 2026`, "Cambio"],
    list.map((r) => [esc(r.name || r.code), fmt.pct(r.pct_2023), fmt.pct(r.pct_2026), `<span class="${r.delta_pp >= 0 ? "up" : "down"}">${fmt.pp(r.delta_pp)}</span>`])));
}

export async function init() {
  T = await load("transfers.json");
  const st = document.getElementById("tr-status");
  if (!T) {
    st.innerHTML = notice("Los movimientos de voto todavía no están publicados.", "empty");
    ["chart-sankey", "chart-fidelidad", "chart-flujos", "chart-cambios"].forEach((id) => empty(id, "Sin datos"));
    return;
  }
  const m = T.meta;
  st.innerHTML = m
    ? (m.data_status_2026 === "provisional" ? notice("Con el escrutinio provisional del 29N 2026. Las cifras se recalcularán con el definitivo.", "info") : "")
    : notice("Hacen falta los resultados de 2023 y de 2026 barrio a barrio para calcular los movimientos de voto.", "warn");
  if (m) {
    document.getElementById("tr-how").innerHTML = howTo(`
      <p>No se puede saber qué votó cada persona: el voto es secreto. Lo que hacemos es comparar el resultado de 2023 y el de 2026 en ${fmt.int(m.n_units)} ${unitLabel(m.unit, true)} que existen en las dos elecciones, y buscar los movimientos entre partidos que mejor explican los cambios en todos a la vez (inferencia ecológica RxC).</p>
      <p>${esc(m.base || "")}. Censo de 2023: ${fmt.int(m.censo_2023)}; censo de 2026: ${fmt.int(m.censo_2026)}. 29N ${statusBadge(m.data_status_2026)}</p>
      <p>Margen de error: intervalo de confianza del 95 % con ${esc(m.n_boot)} réplicas bootstrap. Rango seguro: cotas exactas de Duncan–Davis. Ajuste del modelo: R² = ${fmt.num(m.fit_r2, 3)}.</p>`);
  }
  if (T.links?.length) renderSankey(); else empty("chart-sankey", "Sin movimientos calculados todavía.");
  renderLoyalty();

  pills("tr-mode", [["origin", "Adónde fueron sus votantes"], ["dest", "De dónde vienen sus votantes"]], ui.mode,
    (v) => { ui.mode = v; fillParties(); renderFlows(); }, "Mirar");
  if (T.flows?.length) {
    fillParties();
    renderFlows();
  } else empty("chart-flujos", "Sin datos de movimientos por partido.");

  const all = [...(T.top_changes?.provincias || []), ...(T.top_changes?.municipios || [])];
  const tcParties = [...new Set(all.map((r) => r.party))];
  ui.tcParty = tcParties.find((p) => p !== "PARTICIPACION") || tcParties[0];
  pills("tc-level", [["provincias", "Provincias"], ["municipios", "Municipios de más de 1.000 votantes"]], ui.level,
    (v) => { ui.level = v; renderChanges(); }, "Territorio");
  pills("tc-party", tcParties.map((p) => [p, pname(p), p === "PARTICIPACION" ? "#455a64" : color(p)]), ui.tcParty,
    (v) => { ui.tcParty = v; renderChanges(); }, "Partido");
  renderChanges();
}
