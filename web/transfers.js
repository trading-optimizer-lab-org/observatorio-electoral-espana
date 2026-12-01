// Pestana 3: transferencias 2023 -> 2026 (Sankey, fidelidad, matriz de flujos y territorios que mas cambian).
import { load, plot, fmt, esc, epi, statusBadge, unitLabel, notice, empty, options, table, color, pname, rgba, deltaCell } from "./common.js";

let T = null;
const ui = { party: null, mode: "origin", level: "provincias", tcParty: null };

function rangeTxt(r, unit = " %") {
  return r ? `${fmt.num(r[0])} – ${fmt.num(r[1])}${unit}` : "—";
}

function renderSankey() {
  const nodes = T.nodes;
  const used = new Set(T.links.flatMap((l) => [l.source, l.target]));
  plot("chart-sankey", [{
    type: "sankey", arrangement: "snap", valueformat: ",.0f",
    node: {
      label: nodes.map((n) => `${pname(n.party)} ${n.election}`), color: nodes.map((n) => (used.has(nodes.indexOf(n)) ? color(n.party) : "rgba(0,0,0,0)")),
      pad: 14, thickness: 16, line: { color: "#fff", width: 0.5 },
      hovertemplate: "%{label}<br>%{value:,.0f} electores<extra></extra>",
    },
    link: {
      source: T.links.map((l) => l.source), target: T.links.map((l) => l.target), value: T.links.map((l) => l.value),
      color: T.links.map((l) => rgba(color(nodes[l.source].party), 0.32)),
      customdata: T.links.map((l) => [fmt.int(l.ci?.[0]), fmt.int(l.ci?.[1])]),
      hovertemplate: "%{source.label} → %{target.label}<br>%{value:,.0f} electores<br>IC 95 %: %{customdata[0]} – %{customdata[1]}<extra></extra>",
    },
  }], { margin: { l: 10, r: 10, t: 10, b: 10 }, font: { size: 12 } });
}

function renderLoyalty() {
  const L = T.loyalty.filter((l) => l.pct != null);
  if (!L.length) {
    empty("chart-fidelidad", "Sin datos de fidelidad.");
    return;
  }
  const y = L.map((l) => pname(l.party));
  plot("chart-fidelidad", [{
    type: "bar", orientation: "h", name: "Cota Duncan–Davis", y, base: L.map((l) => l.dd?.[0] ?? null),
    x: L.map((l) => (l.dd ? Math.max(l.dd[1] - l.dd[0], 0.2) : null)),
    marker: { color: L.map((l) => rgba(color(l.party), 0.25)) }, hoverinfo: "skip",
  }, {
    type: "scatter", mode: "markers", name: "Estimación RxC ± IC 95 %", y, x: L.map((l) => l.pct),
    marker: { color: L.map((l) => color(l.party)), size: 11, line: { color: "#fff", width: 1.5 } },
    error_x: { type: "data", symmetric: false, array: L.map((l) => (l.ci ? l.ci[1] - l.pct : 0)), arrayminus: L.map((l) => (l.ci ? l.pct - l.ci[0] : 0)), color: "#1f2933", width: 4 },
    customdata: L.map((l) => [rangeTxt(l.ci), rangeTxt(l.dd)]),
    hovertemplate: "%{y}: %{x:.1f} % repite<br>IC 95 %: %{customdata[0]}<br>Cota exacta: %{customdata[1]}<extra></extra>",
  }], { barmode: "overlay", xaxis: { range: [0, 100], ticksuffix: " %", title: "% de su electorado 2023 que repite en 2026" },
    yaxis: { autorange: "reversed" }, margin: { l: 110, r: 20, t: 10, b: 70 } });
}

function renderFlows() {
  const origin = ui.mode === "origin";
  const rows = T.flows.filter((f) => (origin ? f.origin : f.destination) === ui.party);
  document.getElementById("tr-flow-title").textContent = origin
    ? `Adónde fue el electorado de ${pname(ui.party)} en 2023`
    : `De dónde viene el electorado de ${pname(ui.party)} en 2026`;
  const key = origin ? ["pct_of_origin", "ci", "dd"] : ["pct_of_destination", "ci_dest", "dd_dest"];
  const sorted = [...rows].sort((a, b) => (b[key[0]] ?? 0) - (a[key[0]] ?? 0));
  document.getElementById("tabla-flujos").innerHTML = table(
    [origin ? "Destino 2026" : "Origen 2023", "Electores", "%", "IC 95 % bootstrap", "Cota Duncan–Davis"],
    sorted.map((f) => {
      const p = origin ? f.destination : f.origin;
      return [`<span class="sw" style="background:${color(p)}"></span>${esc(pname(p))}`, fmt.int(f.votes), fmt.pct(f[key[0]]),
        rangeTxt(f[key[1]]), `<span class="epi epi-dd" style="font-size:11px">${rangeTxt(f[key[2]])}</span>`];
    }));
}

function renderChanges() {
  const list = (T.top_changes?.[ui.level] || []).filter((r) => r.party === ui.tcParty);
  const el = document.getElementById("tabla-cambios");
  if (!list.length) {
    el.innerHTML = notice("Sin datos comparables entre 2023 y 2026 a este nivel.", "empty");
    return;
  }
  const unit = ui.tcParty === "PARTICIPACION" ? "Participación" : "% válidos";
  el.innerHTML = table(["Territorio", "Código", `${unit} 2023`, `${unit} 2026`, "Cambio"],
    list.map((r) => [esc(r.name || r.code), esc(r.code), fmt.pct(r.pct_2023), fmt.pct(r.pct_2026), deltaCell(r.delta_pp)]));
}

export async function init() {
  T = await load("transfers.json");
  document.getElementById("tr-epi").innerHTML = epi("ecological_inferred", "bounds_exact");
  const st = document.getElementById("tr-status");
  if (!T) {
    st.innerHTML = notice("Las transferencias aún no están publicadas.", "empty");
    return;
  }
  const m = T.meta;
  st.innerHTML = m
    ? `<p class="meta-line">Unidad: ${unitLabel(m.unit)} (${fmt.int(m.n_units)} comunes) · bootstrap ${m.n_boot} réplicas · R² ${fmt.num(m.fit_r2, 3)}`
      + ` · censo 2023 ${fmt.int(m.censo_2023)} → 2026 ${fmt.int(m.censo_2026)} · 29N ${statusBadge(m.data_status_2026)}</p>`
      + notice(`${esc(m.base)}. Las cifras son estimaciones ecológicas: el votante individual no se observa. Las cotas Duncan–Davis sí son exactas.`, "info")
    : notice("Hacen falta los resultados de 2023 y de 2026 a nivel de sección o municipio para estimar transferencias.", "warn");

  if (T.links?.length) renderSankey(); else empty("chart-sankey", "Sin flujos estimados todavía.");
  renderLoyalty();

  const cats = T.categories || [];
  ui.party = cats[0];
  const sel = document.getElementById("tr-origin");
  sel.innerHTML = options(cats.map((c) => [c, pname(c)]), ui.party);
  sel.onchange = () => { ui.party = sel.value; renderFlows(); };
  document.querySelectorAll("#tab-transferencias [data-flow]").forEach((b) => {
    b.onclick = () => {
      ui.mode = b.dataset.flow;
      document.querySelectorAll("#tab-transferencias [data-flow]").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
      sel.previousSibling.textContent = ui.mode === "origin" ? "Partido de origen (2023) " : "Partido de destino (2026) ";
      renderFlows();
    };
  });
  if (T.flows?.length) renderFlows(); else document.getElementById("tabla-flujos").innerHTML = notice("Sin matriz de flujos.", "empty");

  const tcParties = [...new Set([...(T.top_changes?.provincias || []), ...(T.top_changes?.municipios || [])].map((r) => r.party))];
  ui.tcParty = tcParties[0];
  const tp = document.getElementById("tc-party");
  tp.innerHTML = options(tcParties.map((p) => [p, pname(p)]), ui.tcParty);
  tp.onchange = () => { ui.tcParty = tp.value; renderChanges(); };
  document.getElementById("tc-level").onchange = (e) => { ui.level = e.target.value; renderChanges(); };
  renderChanges();
}
