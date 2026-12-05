// Pestana 6: simulador en vivo del Congreso (52 circunscripciones) y del Senado sobre el escrutinio real.
import {
  ELECTIONS, LABEL, load, plot, fmt, esc, notice, table, tableToggle, howTo, pills, hemicycle as drawHemicycle, ideologyRank, statusBadge,
  color as famColor, pname as famName, cleanName,
} from "./common.js";

const DIVISORS = { dhondt: (k) => k, sainte_lague: (k) => 2 * k - 1 };
const MAJ = [[176, "mayoría absoluta"], [210, "tres quintos"], [234, "dos tercios"]];

let B = null; // simulator_base.json
let E = null; // eleccion activa
const ui = { eid: null, method: "dhondt", scope: "provincial", threshold: 3, pact: new Set() };
let base = {}; // % nacional real por clave
let target = {}; // % nacional simulado por clave
let keyInfo = {};

const keyOf = (p) => (p.party_family && p.party_family !== "OTROS" ? p.party_family : p.party_raw);
const color = (k) => (keyInfo[k]?.family ? famColor(k) : B.parties?.[k]?.color_hex || "#9e9e9e");
const name = (k) => (keyInfo[k]?.family ? famName(k) : cleanName(B.parties?.[k]?.party_name || k));
const order = ideologyRank;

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
function renderPact(seats) {
  const keys = Object.keys(seats).filter((k) => seats[k] > 0).sort((a, b) => order(a) - order(b));
  [...ui.pact].forEach((k) => { if (!seats[k]) ui.pact.delete(k); });
  const sum = [...ui.pact].reduce((a, k) => a + (seats[k] || 0), 0);
  const hit = MAJ.filter(([q]) => sum >= q).pop();
  const pctW = (n) => `${(100 * n) / 350}%`;
  document.getElementById("sim-pact").innerHTML = `
    <div class="pact">${keys.map((k) => `<label><input type="checkbox" value="${esc(k)}"${ui.pact.has(k) ? " checked" : ""}><span class="sw" style="background:${color(k)};margin:0"></span>${esc(name(k))} <strong>${seats[k]}</strong></label>`).join("")}</div>
    <div class="pact-bar"><div class="fill" style="width:${pctW(sum)}">${[...ui.pact].sort((a, b) => order(a) - order(b)).map((k) => `<div style="width:${sum ? (100 * seats[k]) / sum : 0}%;background:${color(k)}"></div>`).join("")}</div>
      ${MAJ.map(([q]) => `<div class="mark" style="left:${pctW(q)}"></div>`).join("")}</div>
    <div class="pact-legend">${MAJ.map(([q]) => `<span style="left:${pctW(q)}">${q}</span>`).join("")}</div>
    <p class="verdict${hit ? " ok" : ""}${sum ? "" : " idle"}" role="status">${!sum ? "Todavía no has marcado ningún partido." : hit ? `✔ ${sum} escaños: ${hit[1]}` : `${sum} escaños: faltan ${176 - sum} para la mayoría absoluta`}</p>
    <p class="footnote">Con 176 escaños se puede investir presidente en la primera votación. Tres quintos (210) y dos tercios (234) hacen falta para reformar la Constitución o elegir algunos cargos.</p>`;
  document.querySelectorAll("#sim-pact input").forEach((cb) => {
    cb.onchange = () => { if (cb.checked) ui.pact.add(cb.value); else ui.pact.delete(cb.value); renderPact(seats); };
  });
}

const SYSTEMS = [["Ley actual: D'Hondt por provincias,<br>mínimo 3 %", "dhondt", "provincial", 3], ["Sainte-Laguë por provincias,<br>mínimo 3 %", "sainte_lague", "provincial", 3],
  ["D'Hondt por provincias,<br>sin mínimo", "dhondt", "provincial", 0], ["D'Hondt por provincias,<br>mínimo 5 %", "dhondt", "provincial", 5],
  ["Una sola lista para toda España,<br>sin mínimo", "dhondt", "single", 0], ["Una sola lista para toda España,<br>mínimo 3 %", "dhondt", "single", 3],
  ["Una sola lista para toda España,<br>mínimo 5 %", "dhondt", "single", 5]];
const oneLine = (l) => l.replace("<br>", " ");
// En pantallas estrechas las reglas se nombran en corto para dejar sitio a las barras.
const SHORT = ["Ley actual", "Sainte-Laguë", "Sin mínimo", "Mínimo 5 %", "Lista única,<br>sin mínimo", "Lista única,<br>mínimo 3 %", "Lista única,<br>mínimo 5 %"];

function renderSystems(keys) {
  const sims = SYSTEMS.map(([l, m, s, t]) => [l, simulate(m, s, t)]);
  const top = keys.filter((k) => sims.some(([, x]) => x.seats[k])).sort((a, b) => order(a) - order(b));
  const node = document.getElementById("chart-systems");
  node.style.height = `${SYSTEMS.length * 58 + 70}px`;
  // Solo se rotula un tramo si el numero cabe dentro sin girarse.
  const narrow = (node.clientWidth || 900) < 600;
  const fits = (n) => n * ((node.clientWidth || 900) - (narrow ? 110 : 230)) / 350 >= 26;
  const yLabels = sims.map(([l], i) => (narrow ? SHORT[i] : l));
  plot(node, top.map((k) => ({
    type: "bar", orientation: "h", name: name(k), y: yLabels, x: sims.map(([, x]) => x.seats[k] || 0),
    marker: { color: color(k), line: { color: "#fff", width: 1 } },
    text: sims.map(([, x]) => (fits(x.seats[k] || 0) ? String(x.seats[k]) : "")), textposition: "inside", insidetextanchor: "middle", textangle: 0,
    customdata: sims.map(([l]) => oneLine(l)),
    hovertemplate: `${esc(name(k))}: %{x} escaños<br>%{customdata}<extra></extra>`,
  })), { barmode: "stack", showlegend: false, xaxis: { range: [0, 350], tickvals: [0, 176, 350], ticktext: ["0", "176", "350"] },
    yaxis: { autorange: "reversed", automargin: true }, margin: { l: 10, r: 10, t: 10, b: 30 },
    shapes: [{ type: "line", x0: 176, x1: 176, y0: -0.5, y1: SYSTEMS.length - 0.5, line: { color: "#18212b", width: 1.5, dash: "dot" } }] });
  document.getElementById("sim-systems").innerHTML = tableToggle(table(["Reglas", ...top.map((k) => esc(name(k))), "Desajuste"],
    sims.map(([l, x]) => [oneLine(l), ...top.map((k) => x.seats[k] || 0), fmt.num(x.gallagher)])));
}

function render() {
  const r = simulate(ui.method, ui.scope, ui.threshold);
  drawHemicycle("sim-hemi", r.seats, { name, col: color });
  renderPact(r.seats);
  const ref = E.national.seats_official || {};
  const hasRef = Object.values(ref).some((v) => v > 0);
  const keys = [...new Set([...Object.keys(r.seats).filter((k) => r.seats[k]), ...Object.keys(ref)])].sort((a, b) => (r.seats[b] || 0) - (r.seats[a] || 0));
  const tv = Object.values(r.votes).reduce((a, b) => a + b, 0);
  const diff = (k) => (r.seats[k] || 0) - (ref[k] || 0);
  document.getElementById("sim-summary").innerHTML = `
    <div class="big-stats">
      <div><strong>${fmt.num(r.gallagher)}</strong>Desajuste entre votos y escaños<br><span class="footnote">0 sería un reparto exactamente proporcional</span></div>
      <div><strong>${fmt.int(r.wasted)}</strong>Votos que no logran escaño<br><span class="footnote">${fmt.pct(r.wastedPct)} de los votos a partidos</span></div>
    </div>`
    + tableToggle(table(["Partido", "% de votos", "Escaños simulados", `Escaños oficiales ${LABEL[ui.eid]}`, "Diferencia"],
      keys.map((k) => [`<span class="sw" style="background:${color(k)}"></span>${esc(name(k))}`, fmt.pct(tv ? (100 * (r.votes[k] || 0)) / tv : null, 2),
        `<strong>${r.seats[k] || 0}</strong>`, hasRef ? ref[k] ?? 0 : "—",
        !hasRef ? "—" : diff(k) ? `<span class="${diff(k) > 0 ? "up" : "down"}">${fmt.signed(diff(k))}</span>` : "="])),
    "Ver escaños y votos de cada partido");
  document.getElementById("sim-marginal").innerHTML = ui.scope === "single"
    ? notice("Con una sola lista para toda España no hay escaños provinciales en el aire.", "empty")
    : `<p class="subtitle">Provincias donde el último escaño se decidió por menos votos, y cuántos le faltaron al partido que se quedó a las puertas.</p>`
      + table(["Provincia", "Lo gana", "Casi lo gana", "Votos que le faltaron"],
        r.marginal.slice(0, 10).map((m) => [esc(m.prov), `<span class="sw" style="background:${color(m.last)}"></span>${esc(name(m.last))}`,
          `<span class="sw" style="background:${color(m.next)}"></span>${esc(name(m.next))}`, `<strong>${fmt.int(m.need)}</strong>`]), "compact")
      + (r.marginal.length > 10 ? tableToggle(table(["Provincia", "Escaños", "Lo gana", "Casi lo gana", "Le faltaron"],
        r.marginal.map((m) => [esc(m.prov), m.seats, esc(name(m.last)), esc(name(m.next)), fmt.int(m.need)]), "compact"), "Ver todas las provincias") : "");
  renderSystems(keys);
  const sen = simulateSenate();
  document.getElementById("sim-senado").innerHTML = !sen ? notice("Sin datos del Senado para esta elección.", "empty")
    : `<p class="subtitle">${sen.total} senadores elegidos en las urnas. ${sen.unchanged ? "Es el reparto oficial." : "Con tus cambios, calculado partido a partido."}</p>`
      + table(["Partido", "Senadores"], Object.entries(sen.seats).filter(([, s]) => s).sort((a, b) => b[1] - a[1])
        .map(([k, s]) => [`<span class="sw" style="background:${color(k)}"></span>${esc(name(k))}`, `<strong>${s}</strong>`]), "compact")
      + (sen.unchanged ? "" : howTo("<p>Cada partido presenta tantos candidatos como votos tiene el elector en su provincia (normalmente tres de cuatro) y todos reciben los votos del partido (art. 166 de la ley electoral). Así se aproxima el reparto sin conocer los votos de cada candidato.</p>"));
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
    + `<p class="footnote">Al subir un partido, los demás bajan en proporción. El cambio se aplica igual en todas las provincias. El voto en blanco (${fmt.pct((100 * blank) / valid)}) no se mueve.</p>`;
  document.querySelectorAll("#sim-sliders .slider-row").forEach((row) => {
    row.querySelectorAll("input").forEach((inp) => { inp.oninput = () => setShare(row.dataset.key, parseFloat(inp.value) || 0); });
  });
  const v = E.validation || {};
  const status = [].concat(E.data_status || []);
  document.getElementById("sim-validation").innerHTML = (status.includes("provisional") ? notice("Se parte del escrutinio provisional del 29N 2026.", "info") : "")
    + howTo(`<p>${LABEL[ui.eid]} ${status.map(statusBadge).join(" ")}. `
      + (v.official_available ? (v.matches_official ? "Con el resultado real, el simulador reproduce exactamente los escaños oficiales." : `Hay ${v.mismatches?.length || 0} diferencias con los escaños oficiales.`) : "No hay escaños oficiales con los que comparar.")
      + ` Escaños por provincia según la población de cada elección (Madrid ${B.seats_by_election?.[ui.eid]?.["28"] ?? "—"}, Cádiz ${B.seats_by_election?.[ui.eid]?.["11"] ?? "—"}).</p>`
      + "<p>El desajuste entre votos y escaños es el índice de Gallagher: compara el % de votos y el % de escaños de cada partido. Los votos que no logran escaño son los de partidos que se quedan sin representante en su provincia.</p>");
  render();
}

export async function init() {
  const root = document.getElementById("sim-root");
  root.innerHTML = `<p class="loading">Cargando el simulador…</p>`;
  B = await load("simulator_base.json");
  const els = ELECTIONS.filter((e) => B?.elections?.[e]?.circunscripciones?.length);
  if (!els.length) {
    root.innerHTML = notice("El simulador estará disponible cuando se publiquen los resultados por provincia.", "empty");
    return;
  }
  ui.eid = els[els.length - 1];
  root.innerHTML = `
    <div class="toolbar">
      <div class="field"><span class="field-label">Partir de</span><div id="sim-eid"></div></div>
      <div class="field"><span class="field-label">Reparto</span><div id="sim-method"></div></div>
    </div>
    <div class="toolbar">
      <div class="field"><span class="field-label">Circunscripciones</span><div id="sim-scope"></div></div>
      <div class="field"><span class="field-label">Mínimo para entrar</span><div id="sim-thr"></div></div>
      <button type="button" class="btn-ghost" id="sim-reset">Volver al resultado real</button>
    </div>
    <div id="sim-validation"></div>
    <div class="sim-grid">
      <article class="card"><h3>Mueve el voto</h3><p class="subtitle">% de votos de cada partido en toda España.</p><div id="sim-sliders"></div></article>
      <div>
        <article class="card"><h3>Así quedaría el Congreso</h3><div id="sim-hemi" class="chart chart-hemi"></div><div id="sim-summary"></div></article>
        <article class="card"><h3>¿Les da para gobernar?</h3><p class="subtitle">Marca partidos para sumar sus escaños.</p><div id="sim-pact"></div></article>
      </div>
    </div>
    <article class="card"><h3>El mismo voto con otras reglas</h3><p class="subtitle">Cuántos escaños tendría cada partido con otros sistemas. La línea de puntos marca la mayoría absoluta.</p>
      <div id="chart-systems" class="chart"></div><div id="sim-systems"></div></article>
    <div class="grid-2">
      <article class="card"><h3>Escaños en el aire</h3><div id="sim-marginal"></div></article>
      <article class="card"><h3>Senado</h3><div id="sim-senado"></div></article>
    </div>`;
  pills("sim-eid", els.map((e) => [e, `Resultado ${LABEL[e]}`]), ui.eid, (v) => { ui.eid = v; loadElection(); }, "Partir de");
  pills("sim-method", [["dhondt", "D'Hondt (el actual)"], ["sainte_lague", "Sainte-Laguë (más proporcional)"]], ui.method, (v) => { ui.method = v; schedule(); }, "Reparto");
  pills("sim-scope", [["provincial", "Por provincias (el actual)"], ["single", "Una sola para toda España"]], ui.scope, (v) => { ui.scope = v; schedule(); }, "Circunscripciones");
  pills("sim-thr", [["0", "Sin mínimo"], ["3", "3 % (el actual)"], ["5", "5 %"]], String(ui.threshold), (v) => { ui.threshold = Number(v); schedule(); }, "Mínimo para entrar");
  document.getElementById("sim-reset").onclick = loadElection;
  loadElection();
}
