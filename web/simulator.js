// Pestana 6: simulador en vivo del Congreso (52 circunscripciones) y del Senado sobre el escrutinio real.
import { ELECTIONS, LABEL, load, plot, fmt, esc, notice, options, table, color as famColor, pname as famName, statusBadge } from "./common.js";

const DIVISORS = { dhondt: (k) => k, sainte_lague: (k) => 2 * k - 1 };
const IDEOLOGY = ["PODEMOS", "SUMAR", "SUMAR_PODEMOS", "EH_BILDU", "BNG", "ERC", "PSOE", "PNV", "JUNTS", "CC", "UPN", "PP", "SALF", "VOX"];
const MAJ = [[176, "mayoría absoluta"], [210, "tres quintos"], [234, "dos tercios"]];

let B = null; // simulator_base.json
let E = null; // eleccion activa
const ui = { eid: null, method: "dhondt", scope: "provincial", threshold: 3, pact: new Set() };
let base = {}; // % nacional real por clave
let target = {}; // % nacional simulado por clave
let keyInfo = {};

const keyOf = (p) => (p.party_family && p.party_family !== "OTROS" ? p.party_family : p.party_raw);
const color = (k) => (keyInfo[k]?.family ? famColor(k) : B.parties?.[k]?.color_hex || "#9e9e9e");
const name = (k) => (keyInfo[k]?.family ? famName(k) : B.parties?.[k]?.party_name || k);
const order = (k) => {
  const i = IDEOLOGY.indexOf(k);
  return i < 0 ? IDEOLOGY.indexOf("CC") + 0.5 : i;
};

// Reparto por cocientes con barrera sobre votos validos (candidaturas + blancos), igual que dhondt.allocate.
export function allocate(votes, seats, blank, threshold, method) {
  const div = DIVISORS[method];
  const valid = Object.values(votes).reduce((a, b) => a + b, 0) + blank;
  const tv = threshold * valid;
  const q = [];
  for (const [p, v] of Object.entries(votes)) {
    if (v <= 0 || v < tv) continue;
    for (let k = 1; k <= seats; k++) q.push([v / div(k), v, p]);
  }
  q.sort((a, b) => b[0] - a[0] || b[1] - a[1] || (a[2] < b[2] ? -1 : 1));
  const out = Object.fromEntries(Object.keys(votes).map((p) => [p, 0]));
  q.slice(0, seats).forEach(([, , p]) => { out[p] += 1; });
  return { seats: out, last: q[seats - 1] || null, loser: q[seats] || null };
}

function gallagher(votes, seats) {
  const tv = Object.values(votes).reduce((a, b) => a + b, 0);
  const ts = Object.values(seats).reduce((a, b) => a + b, 0);
  if (!tv || !ts) return 0;
  const keys = new Set([...Object.keys(votes), ...Object.keys(seats)]);
  let sq = 0;
  keys.forEach((k) => { sq += ((100 * (votes[k] || 0)) / tv - (100 * (seats[k] || 0)) / ts) ** 2; });
  return Math.sqrt(sq / 2);
}

function factors() {
  return Object.fromEntries(Object.keys(base).map((k) => [k, base[k] > 0 ? target[k] / base[k] : 1]));
}

function circVotes(c, f) {
  const v = {};
  c.parties.forEach((p) => {
    const k = keyOf(p);
    v[k] = (v[k] || 0) + Math.round(p.votes * (f[k] ?? 1));
  });
  return v;
}

// Simula el Congreso con el sistema indicado. Devuelve escanos nacionales, votos, marginales y desperdicio.
function simulate(method, scope, threshold) {
  const f = factors();
  const nat = {};
  const seats = {};
  let blank = 0;
  let wasted = 0;
  const marginal = [];
  const circs = E.circunscripciones.map((c) => ({ c, v: circVotes(c, f) }));
  circs.forEach(({ c, v }) => {
    blank += c.blancos || 0;
    Object.entries(v).forEach(([k, x]) => { nat[k] = (nat[k] || 0) + x; });
  });
  if (scope === "single") {
    const a = allocate(nat, 350, blank, threshold / 100, method);
    Object.assign(seats, a.seats);
    Object.entries(nat).forEach(([k, x]) => { if (!a.seats[k]) wasted += x; });
  } else {
    circs.forEach(({ c, v }) => {
      const single = (B.rules?.single_member || []).includes(c.prov_code);
      const a = allocate(v, c.seats, c.blancos || 0, single ? 0 : threshold / 100, method);
      Object.entries(a.seats).forEach(([k, s]) => { seats[k] = (seats[k] || 0) + s; if (!s) wasted += v[k]; });
      if (a.last && a.loser) {
        const div = DIVISORS[method];
        const [ql, , pl] = a.last;
        const [, vl, pn] = a.loser;
        const need = Math.floor(ql * div(a.seats[pn] + 1)) + 1 - vl;
        marginal.push({ prov: c.prov_name, seats: c.seats, last: pl, next: pn, need: Math.max(need, 1) });
      }
    });
  }
  const total = Object.values(nat).reduce((a, b) => a + b, 0);
  return { seats, votes: nat, marginal: marginal.sort((a, b) => a.need - b.need), wasted, wastedPct: total ? (100 * wasted) / total : 0, gallagher: gallagher(nat, seats) };
}

function simulateSenate() {
  const S = E.senado;
  if (!S?.circunscripciones?.length) return null;
  const f = factors();
  const unchanged = Object.values(f).every((x) => Math.abs(x - 1) < 1e-9);
  const seats = {};
  S.circunscripciones.filter((c) => c.available).forEach((c) => {
    if (unchanged) {
      c.parties.forEach((p) => { const k = keyOf(p); seats[k] = (seats[k] || 0) + (p.seats || 0); });
      return;
    }
    const v = circVotes(c, f);
    const per = Math.min(c.max_votes, c.seats);
    const cands = Object.entries(v).filter(([, x]) => x > 0).flatMap(([k, x]) => Array(per).fill([x, k]));
    cands.sort((a, b) => b[0] - a[0] || (a[1] < b[1] ? -1 : 1));
    cands.slice(0, c.seats).forEach(([, k]) => { seats[k] = (seats[k] || 0) + 1; });
  });
  return { seats, unchanged, total: S.seats_total };
}

// ---------------------------------------------------------------- render
function hemicycle(seats) {
  const keys = Object.keys(seats).filter((k) => seats[k] > 0).sort((a, b) => order(a) - order(b));
  const total = keys.reduce((a, k) => a + seats[k], 0);
  const rows = Math.max(4, Math.round(Math.sqrt(total / 2.6)));
  const radii = Array.from({ length: rows }, (_, i) => 1 + (i * 1.2) / rows);
  const sumR = radii.reduce((a, b) => a + b, 0);
  let per = radii.map((r) => Math.floor((total * r) / sumR));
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
  const traces = keys.map((k) => {
    const idx = owner.map((o, i) => (o === k ? i : -1)).filter((i) => i >= 0);
    return { type: "scatter", mode: "markers", name: `${name(k)} ${seats[k]}`, x: idx.map((i) => pts[i][1]), y: idx.map((i) => pts[i][2]),
      marker: { color: color(k), size: total > 300 ? 9 : 11, line: { color: "#fff", width: 0.5 } }, hovertemplate: `${esc(name(k))}: ${seats[k]} escaños<extra></extra>` };
  });
  return plot("sim-hemi", traces, {
    xaxis: { visible: false, range: [-2.35, 2.35] }, yaxis: { visible: false, range: [-0.15, 2.35], scaleanchor: "x" },
    margin: { l: 0, r: 0, t: 0, b: 0 }, legend: { orientation: "h", y: -0.02 }, showlegend: true,
    annotations: [{ x: 0, y: 0.15, text: `<b>${total}</b><br>escaños`, showarrow: false, font: { size: 16 } }],
  }, { displayModeBar: false });
}

function renderPact(seats) {
  const keys = Object.keys(seats).filter((k) => seats[k] > 0).sort((a, b) => order(a) - order(b));
  [...ui.pact].forEach((k) => { if (!seats[k]) ui.pact.delete(k); });
  const sum = [...ui.pact].reduce((a, k) => a + (seats[k] || 0), 0);
  const hit = MAJ.filter(([q]) => sum >= q).pop();
  const pctW = (n) => `${(100 * n) / 350}%`;
  document.getElementById("sim-pact").innerHTML = `
    <div class="pact">${keys.map((k) => `<label><input type="checkbox" value="${esc(k)}"${ui.pact.has(k) ? " checked" : ""}><span class="sw" style="background:${color(k)}"></span>${esc(name(k))} ${seats[k]}</label>`).join("")}</div>
    <div class="pact-bar"><div class="fill" style="width:${pctW(sum)}">${[...ui.pact].sort((a, b) => order(a) - order(b)).map((k) => `<div style="width:${sum ? (100 * seats[k]) / sum : 0}%;background:${color(k)}"></div>`).join("")}</div>
      ${MAJ.map(([q]) => `<div class="mark" style="left:${pctW(q)}"></div>`).join("")}</div>
    <div class="pact-legend"><span>0</span>${MAJ.map(([q, l]) => `<span>${q} ${l}</span>`).join("")}<span>350</span></div>
    <p class="verdict">${sum} escaños${hit ? `: ${hit[1]} ✔` : sum ? `: faltan ${176 - sum} para la mayoría absoluta` : ""}</p>`;
  document.querySelectorAll("#sim-pact input").forEach((cb) => {
    cb.onchange = () => { if (cb.checked) ui.pact.add(cb.value); else ui.pact.delete(cb.value); renderPact(seats); };
  });
}

function render() {
  const r = simulate(ui.method, ui.scope, ui.threshold);
  hemicycle(r.seats);
  renderPact(r.seats);
  const ref = E.national.seats_official || {};
  const hasRef = Object.values(ref).some((v) => v > 0);
  const keys = [...new Set([...Object.keys(r.seats).filter((k) => r.seats[k]), ...Object.keys(ref)])].sort((a, b) => (r.seats[b] || 0) - (r.seats[a] || 0));
  const tv = Object.values(r.votes).reduce((a, b) => a + b, 0);
  document.getElementById("sim-summary").innerHTML = `<p class="meta-line">Índice de Gallagher: <strong>${fmt.num(r.gallagher, 2)}</strong> · votos sin representación: <strong>${fmt.int(r.wasted)}</strong> (${fmt.pct(r.wastedPct)})</p>`
    + table(["Partido", "% votos a candidaturas", "Escaños simulados", `Escaños oficiales ${LABEL[ui.eid]}`, "Diferencia"],
      keys.map((k) => [`<span class="sw" style="background:${color(k)}"></span>${esc(name(k))}`, fmt.pct(tv ? (100 * (r.votes[k] || 0)) / tv : null, 2),
        `<strong>${r.seats[k] || 0}</strong>`, hasRef ? ref[k] ?? 0 : "—", !hasRef ? "—" : (r.seats[k] || 0) - (ref[k] || 0) ? `<span class="${(r.seats[k] || 0) > (ref[k] || 0) ? "up" : "down"}">${fmt.signed((r.seats[k] || 0) - (ref[k] || 0))}</span>` : "="]));
  document.getElementById("sim-marginal").innerHTML = ui.scope === "single"
    ? notice("Con circunscripción única no hay escaños provinciales marginales.", "empty")
    : table(["Circunscripción", "Esc.", "Último", "Siguiente", "Le faltan"],
      r.marginal.map((m) => [esc(m.prov), m.seats, `<span class="sw" style="background:${color(m.last)}"></span>${esc(name(m.last))}`,
        `<span class="sw" style="background:${color(m.next)}"></span>${esc(name(m.next))}`, `<strong>${fmt.int(m.need)}</strong>`]));
  const systems = [["D'Hondt provincial 3 % (ley actual)", "dhondt", "provincial", 3], ["Sainte-Laguë provincial 3 %", "sainte_lague", "provincial", 3],
    ["D'Hondt provincial 0 %", "dhondt", "provincial", 0], ["D'Hondt provincial 5 %", "dhondt", "provincial", 5],
    ["Circunscripción única 0 %", "dhondt", "single", 0], ["Circunscripción única 3 %", "dhondt", "single", 3], ["Circunscripción única 5 %", "dhondt", "single", 5]];
  const sims = systems.map(([l, m, s, t]) => [l, simulate(m, s, t)]);
  const top = keys.filter((k) => sims.some(([, x]) => x.seats[k])).slice(0, 12);
  document.getElementById("sim-systems").innerHTML = table(["Sistema", ...top.map((k) => esc(name(k))), "Gallagher"],
    sims.map(([l, x]) => [l, ...top.map((k) => x.seats[k] || 0), fmt.num(x.gallagher, 2)]));
  const sen = simulateSenate();
  document.getElementById("sim-senado").innerHTML = !sen ? notice("Sin datos del Senado para esta elección.", "empty")
    : `<p class="meta-line">${sen.total} escaños de elección directa. ${sen.unchanged ? "Reparto oficial calculado sobre el escrutinio real." : "Con cambios de voto se aproxima por partido: cada partido presenta tantos candidatos como votos tiene el elector y todos reciben sus votos (art. 166 LOREG)."}</p>`
      + table(["Partido", "Senadores"], Object.entries(sen.seats).filter(([, s]) => s).sort((a, b) => b[1] - a[1])
        .map(([k, s]) => [`<span class="sw" style="background:${color(k)}"></span>${esc(name(k))}`, `<strong>${s}</strong>`]));
}

let raf = 0;
function schedule() {
  cancelAnimationFrame(raf);
  raf = requestAnimationFrame(render);
}

function setShare(k, val) {
  const S = Object.values(target).reduce((a, b) => a + b, 0);
  const t = Math.min(Math.max(val, 0), S);
  const others = S - target[k];
  const scale = others > 0 ? (S - t) / others : 0;
  target = Object.fromEntries(Object.entries(target).map(([kk, v]) => [kk, kk === k ? t : v * scale]));
  document.querySelectorAll("#sim-sliders .slider-row").forEach((row) => {
    const kk = row.dataset.key;
    row.querySelector("input[type=range]").value = target[kk].toFixed(1);
    row.querySelector("input[type=number]").value = target[kk].toFixed(1);
  });
  schedule();
}

function loadElection() {
  E = B.elections[ui.eid];
  const nat = {};
  let blank = 0;
  keyInfo = {};
  E.circunscripciones.forEach((c) => {
    blank += c.blancos || 0;
    c.parties.forEach((p) => {
      const k = keyOf(p);
      nat[k] = (nat[k] || 0) + p.votes;
      keyInfo[k] = { family: Boolean(p.party_family && p.party_family !== "OTROS") };
    });
  });
  const valid = Object.values(nat).reduce((a, b) => a + b, 0) + blank;
  base = Object.fromEntries(Object.entries(nat).map(([k, v]) => [k, (100 * v) / valid]));
  target = { ...base };
  ui.pact = new Set();
  const main = Object.keys(base).filter((k) => base[k] >= 0.3).sort((a, b) => base[b] - base[a]);
  document.getElementById("sim-sliders").innerHTML = main.map((k) => `
    <div class="slider-row" data-key="${esc(k)}"><span class="name" title="${esc(name(k))}"><span class="sw" style="background:${color(k)}"></span>${esc(name(k))}</span>
      <input type="range" min="0" max="60" step="0.1" value="${base[k].toFixed(1)}" aria-label="% de ${esc(name(k))}">
      <input type="number" min="0" max="100" step="0.1" value="${base[k].toFixed(1)}" aria-label="% de ${esc(name(k))}"></div>`).join("")
    + `<p class="footnote">% sobre votos válidos (incluye ${fmt.pct((100 * blank) / valid, 2)} de voto en blanco, fijo). Al mover un partido, el resto se reajusta en proporción. El cambio se aplica igual en las 52 circunscripciones (swing proporcional).</p>`;
  document.querySelectorAll("#sim-sliders .slider-row").forEach((row) => {
    row.querySelectorAll("input").forEach((inp) => { inp.oninput = () => setShare(row.dataset.key, parseFloat(inp.value) || 0); });
  });
  const v = E.validation || {};
  document.getElementById("sim-validation").innerHTML = `${LABEL[ui.eid]} ${(E.data_status || []).map(statusBadge).join(" ")} · `
    + (v.official_available ? (v.matches_official ? "✔ el motor reproduce exactamente los escaños oficiales" : `⚠ ${v.mismatches?.length || 0} diferencias con los escaños oficiales`) : "sin escaños oficiales para validar")
    + ` · Madrid ${B.seats_by_election?.[ui.eid]?.["28"] ?? "—"} escaños, Cádiz ${B.seats_by_election?.[ui.eid]?.["11"] ?? "—"}`;
  render();
}

export async function init() {
  const root = document.getElementById("sim-root");
  root.innerHTML = `<p class="loading">Cargando base del simulador…</p>`;
  B = await load("simulator_base.json");
  const els = ELECTIONS.filter((e) => B?.elections?.[e]?.circunscripciones?.length);
  if (!els.length) {
    root.innerHTML = notice(`El simulador necesita <code>simulator_base.json</code> con resultados por circunscripción.${B?.warnings?.length ? ` Avisos: ${B.warnings.map(esc).join(" · ")}` : ""}`, "empty");
    return;
  }
  ui.eid = els[els.length - 1];
  root.innerHTML = `
    <div class="controls">
      <label>Base <select id="sim-eid">${options(els.map((e) => [e, `Resultados ${LABEL[e]}`]), ui.eid)}</select></label>
      <label>Fórmula <select id="sim-method">${options([["dhondt", "D'Hondt"], ["sainte_lague", "Sainte-Laguë"]], ui.method)}</select></label>
      <label>Circunscripción <select id="sim-scope">${options([["provincial", "Provincial (52)"], ["single", "Única nacional (350)"]], ui.scope)}</select></label>
      <label>Barrera <select id="sim-thr">${options([["0", "0 %"], ["3", "3 % (ley actual)"], ["5", "5 %"]], String(ui.threshold))}</select></label>
      <button class="btn-ghost" id="sim-reset">Volver al resultado real</button>
    </div>
    <p class="meta-line" id="sim-validation"></p>
    <div class="sim-grid">
      <article class="card"><h3>Voto nacional</h3><div id="sim-sliders"></div></article>
      <div>
        <article class="card"><h3>Congreso simulado</h3><div id="sim-hemi" class="chart"></div><div id="sim-summary"></div></article>
        <article class="card"><h3>Pactómetro</h3><p class="hint">Marca partidos para sumar sus escaños simulados.</p><div id="sim-pact"></div></article>
      </div>
    </div>
    <div class="grid-2">
      <article class="card"><h3>Escaños marginales: a cuántos votos está el último escaño</h3><div id="sim-marginal"></div></article>
      <article class="card"><h3>Senado</h3><div id="sim-senado"></div></article>
    </div>
    <article class="card"><h3>El mismo voto con otros sistemas electorales</h3><div id="sim-systems"></div></article>`;
  document.getElementById("sim-eid").onchange = (e) => { ui.eid = e.target.value; loadElection(); };
  document.getElementById("sim-method").onchange = (e) => { ui.method = e.target.value; schedule(); };
  document.getElementById("sim-scope").onchange = (e) => { ui.scope = e.target.value; schedule(); };
  document.getElementById("sim-thr").onchange = (e) => { ui.threshold = Number(e.target.value); schedule(); };
  document.getElementById("sim-reset").onclick = loadElection;
  loadElection();
}
