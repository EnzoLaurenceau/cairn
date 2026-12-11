// Cairn viewer: cytoscape draws the graph, Relate WASM answers Cypher in the tab.
// Static mode loads snapshot.json. Live mode polls the daemon's GET /graph every second.
import { openDb, exec, loadSnapshot, QUERIES, whatIf } from "./graphdb.js";

const $ = (id) => document.getElementById(id);
const params = new URLSearchParams(location.search);
const RED = "#FF5A36", BONE = "#E6E1D3", INK = "#14171C", DIM = "#8B8A84"; // same palette as scan.html

const jsErrors = [];
let cy, db, snap = null, dbStale = true, live = false, timer = null, lastSeq = null, preset = null;

// ---------- graph drawing ----------
function initCy() {
  const font = '"Barlow Condensed", "Arial Narrow", sans-serif';
  cy = cytoscape({
    container: $("cy"),
    style: [
      { selector: "node", style: { label: "data(name)", color: BONE, "font-family": font, "font-size": 10, "text-valign": "bottom",
          "text-margin-y": 3, "background-color": INK, "border-width": 2, "border-color": DIM, width: 16, height: 16,
          "transition-property": "border-color, border-width, background-color, opacity", "transition-duration": "200ms" } },
      { selector: 'node[label="Agent"]', style: { shape: "ellipse", width: 36, height: 36, "border-color": BONE, "font-size": 12, "font-weight": 700 } },
      { selector: 'node[label="Task"]', style: { shape: "round-rectangle", width: 40, height: 22, "text-valign": "center", "text-margin-y": 0, "font-size": 11, "font-weight": 700 } },
      { selector: "node.claimed", style: { "background-color": RED, "border-color": RED, color: INK } },
      { selector: "node.done", style: { "background-color": BONE, "border-color": BONE, color: INK } },
      { selector: "node.blocked", style: { "border-style": "dashed" } },
      { selector: 'node[label="Decision"]', style: { shape: "diamond", width: 20, height: 20, "border-color": BONE } },
      { selector: "node.superseded", style: { opacity: 0.35 } },
      { selector: 'node[label="Evidence"]', style: { shape: "ellipse", width: 9, height: 9, "background-color": DIM, "font-size": 0 } },
      { selector: 'node[label="Artifact"]', style: { shape: "rectangle", width: 22, height: 12, "border-width": 1, "font-size": 9, color: DIM } },
      { selector: 'node[label="Run"]', style: { shape: "hexagon", width: 28, height: 28, "border-color": BONE } },
      // premises are the stones at the bottom of the cairn: a heavy shape, red when the fact no longer holds
      { selector: 'node[label="Premise"]', style: { shape: "round-octagon", width: 28, height: 24, "background-color": INK,
          "border-width": 2, "border-color": BONE, "font-size": 10, "font-weight": 700 } },
      { selector: 'node[label="Premise"].broken', style: { "border-color": RED, "border-width": 4, color: RED } },
      { selector: 'node[label="Premise"].unprobed', style: { "border-style": "dashed", "border-color": DIM } },
      { selector: "edge[type='JUSTIFIES'], edge[type='RESTS_ON']", style: { width: 1.5, "line-color": "#5a646d", "target-arrow-color": "#5a646d" } },
      { selector: "edge", style: { width: 1, "line-color": "#3a444d", "target-arrow-color": "#3a444d", "target-arrow-shape": "triangle", "arrow-scale": 0.6,
          "curve-style": "bezier", opacity: 0.8, "transition-property": "line-color, width, opacity", "transition-duration": "200ms" } },
      { selector: "edge[type='CLAIMED']", style: { width: 2, "line-color": BONE, "target-arrow-color": BONE } },
      { selector: "edge[type='EDITED'], edge[type='PART_OF']", style: { opacity: 0.35 } },
      { selector: "edge[type='REFUTES'], edge[type='CONTRADICTS']", style: { width: 3, "line-color": RED, "target-arrow-color": RED, "line-style": "dashed" } },
      { selector: "edge.lost", style: { width: 4, "line-color": RED, "target-arrow-color": RED, "line-style": "dashed", opacity: 1, "z-index": 99 } },
      { selector: "node.flash", style: { "border-color": RED, "border-width": 6 } },
      { selector: "node.won", style: { "border-color": BONE, "border-width": 6 } },
      { selector: ".dim", style: { opacity: 0.12 } },
      { selector: "node.hit", style: { "border-color": RED, "border-width": 5, opacity: 1 } },
      { selector: "edge.hit", style: { "line-color": RED, "target-arrow-color": RED, width: 3, opacity: 1 } },
      { selector: "node.fallen", style: { "background-color": RED, "border-color": RED, "border-width": 3, color: BONE, opacity: 1,
          "transition-property": "background-color, border-color, opacity", "transition-duration": "300ms" } },
      { selector: "node.shaken", style: { "background-color": "#7a2418", "border-color": RED, "border-width": 3, color: BONE,
          "font-size": 11, opacity: 1 } },
    ],
  });
  cy.on("tap", (e) => { if (e.target === cy) clearHits(); });
}

const display = (n) => (n.label === "Agent" ? n.props.name : n.label === "Artifact" ? n.id.split("/").pop() : n.id);

function syncGraph(s) {
  const fresh = cy.elements().not(".temp").empty();
  const done = new Set(s.nodes.filter((n) => n.label === "Task" && n.props.status === "done").map((n) => n.id));
  const blocked = new Set(s.edges.filter((e) => e.type === "DEPENDS_ON" && !done.has(e.target)).map((e) => e.source));
  const seen = new Set();
  let added = 0;
  cy.batch(() => {
    for (const n of s.nodes) {
      seen.add(n.id);
      const classes = n.label === "Task" ? `${n.props.status}${n.props.status === "todo" && blocked.has(n.id) ? " blocked" : ""}`
        : n.label === "Decision" || n.label === "Premise" ? n.props.status : "";
      const el = cy.getElementById(n.id);
      if (el.empty()) {
        added++;
        const box = { w: cy.width() || 800, h: cy.height() || 600 };
        cy.add({ group: "nodes", data: { id: n.id, label: n.label, name: display(n) }, classes,
          position: { x: box.w / 2 + (Math.random() - 0.5) * 200, y: box.h / 2 + (Math.random() - 0.5) * 200 } });
      } else {
        el.removeClass("todo claimed done blocked active superseded holds broken unprobed unchecked").addClass(classes); // keep flash/won/hit
      }
    }
    const count = new Map();
    for (const e of s.edges) {
      const base = `${e.type}|${e.source}|${e.target}`;
      const i = count.get(base) ?? 0;
      count.set(base, i + 1);
      const id = `${base}|${i}`;
      seen.add(id);
      if (cy.getElementById(id).empty() && cy.getElementById(e.source).nonempty() && cy.getElementById(e.target).nonempty()) {
        added++;
        cy.add({ group: "edges", data: { id, source: e.source, target: e.target, type: e.type } });
      }
    }
    cy.elements().not(".temp").filter((el) => !seen.has(el.id())).remove();
  });
  if (added) {
    cy.layout({ name: "cose", animate: !fresh, animationDuration: 600, randomize: fresh, fit: fresh, padding: 40, nodeRepulsion: () => 14000,
      idealEdgeLength: () => 60, numIter: fresh ? 1500 : 300 }).run();
  }
}

function setSnapshot(s) {
  snap = s;
  dbStale = true;
  syncGraph(s);
  const tasks = s.nodes.filter((n) => n.label === "Task");
  const goal = s.nodes.find((n) => n.label === "Run")?.props.goal ?? "";
  $("subtitle").textContent =
    `${goal} · ${tasks.filter((t) => t.props.status === "done").length}/${tasks.length} tasks done · ${s.nodes.length} nodes, ${s.edges.length} edges`;
  showStones(s);
}

// ---------- premises: pull a stone, watch what falls ----------
const MARK = { holds: "●", broken: "✕", unprobed: "○", unchecked: "○", error: "?" };
const RANK = { broken: 0, error: 1, holds: 2, unchecked: 3, unprobed: 4 };

function showStones(s) {
  const prem = s.nodes.filter((n) => n.label === "Premise")
    .sort((a, b) => RANK[a.props.status] - RANK[b.props.status] || a.id.localeCompare(b.id));
  $("stones-box").hidden = !prem.length;
  $("score").style.display = prem.length ? "block" : "none";
  if (!prem.length) return;
  $("stones").replaceChildren(...prem.map((n) => {
    const b = document.createElement("button");
    b.className = `stone ${n.props.status}`;
    b.textContent = `${MARK[n.props.status] ?? "○"} ${n.props.statement}`;
    b.title = `${n.id} · ${n.props.status}${n.props.observed ? ` · seen: ${n.props.observed}` : ""}` +
      `${n.props.relate ? ` · relate ${n.props.relate}, ${n.props.checked_at}` : ""} · source ${n.props.source}`;
    b.onclick = () => pullStone(n.id);
    return b;
  }));
  const broken = prem.filter((n) => n.props.status === "broken");
  const probed = prem.filter((n) => n.props.probed);
  const at = prem.find((n) => n.props.checked_at)?.props;
  $("score").innerHTML = at
    ? `${probed.length - broken.length}/${probed.length} re-checked facts still hold · <b>${broken.length} no longer hold${broken.length === 1 ? "s" : ""}</b> · ` +
      `${prem.length - probed.length} never tested <span class="when">(relate ${at.relate}, ${at.checked_at.slice(0, 10)})</span>`
    : probed.length  // demo data: checked by hand, no relate run to date it
      ? `${probed.length - broken.length}/${probed.length} facts still hold · <b>${broken.length} no longer hold${broken.length === 1 ? "s" : ""}</b>`
      : `${prem.length} facts under this code, never re-checked: python -m cairn verify`;
}

let pullTimers = [];
async function pullStone(pid) {
  pullTimers.forEach(clearTimeout);
  pullTimers = [];
  const w = whatIf(await ensureDb(), pid);
  const step = 450;
  const lit = (ids, cls) => cy.nodes().filter((n) => ids.includes(n.id())).removeClass("dim").addClass(cls);
  clearHits();
  cy.elements().not(".temp").addClass("dim");
  cy.nodes().removeClass("fallen shaken");
  lit([pid], "fallen");
  const last = Math.max(0, ...w.decisions.map((d) => d.wave));
  for (let k = 1; k <= last; k++) {
    pullTimers.push(setTimeout(() => lit(w.decisions.filter((d) => d.wave === k).map((d) => d.id), "fallen"), k * step));
  }
  pullTimers.push(setTimeout(() => lit(w.files, "shaken"), (last + 1) * step));
  pullTimers.push(setTimeout(() => {
    lit(w.work.map((x) => x.id), "shaken");
    const on = cy.nodes(".fallen, .shaken");
    on.edgesWith(on).removeClass("dim").addClass("hit");
  }, (last + 2) * step));

  const n = (x, one, many) => `${x} ${x > 1 ? many : one}`;
  const statement = snap.nodes.find((x) => x.id === pid)?.props.statement ?? pid;
  const out = document.createElement("div");
  out.className = "cascade";
  out.innerHTML = `<p class="if"></p><p class="sum"></p><ol></ol>`;
  out.querySelector(".if").textContent = `If this fact stopped being true: "${statement}"`;
  out.querySelector(".sum").textContent = w.decisions.length
    ? `${n(w.decisions.length, "decision falls", "decisions fall")} in ${n(last, "wave", "waves")} · ` +
      `${n(w.files.length, "file to review", "files to review")} · ` +
      (w.quotes.length ? "" : `${w.tests.length ? n(w.tests.length, "test to rerun", "tests to rerun") : "no test covers it"} · `) +
      (w.quotes.length
        ? `${n(w.quotes.length, "quote", "quotes")} already sent, €${w.quotesEur.toLocaleString("en")} to re-check before the customer signs`
        : `≈ ${Math.round(w.minutes)} min and €${w.eur.toFixed(2)} of agent work at stake`)
    : "Nothing rests on this fact.";
  const ol = out.querySelector("ol");
  for (const d of w.decisions) {
    const li = document.createElement("li");
    li.textContent = `wave ${d.wave} · ${d.id} · ${d.summary}`;
    ol.append(li);
  }
  for (const f of w.files) {
    const li = document.createElement("li");
    li.className = "file";
    li.textContent = `to review · ${f}`;
    ol.append(li);
  }
  $("out").replaceChildren(out);
  $("fall").textContent = out.querySelector(".sum").textContent;
  status(`cascade computed by Relate WASM in this tab · ${w.decisions.length + w.files.length} items`);
  return w;
}

// ---------- live mode: claim outcomes ----------
function handleEvents(events) {
  const won = events.filter((e) => e.kind === "claimed").length;
  const lost = events.filter((e) => e.kind === "conflict").length;
  $("score").style.display = "block";
  $("score").innerHTML = `${won} claims won · <b>${lost} races lost</b>`;
  const top = events.length ? events[events.length - 1].seq : 0;
  if (lastSeq !== null) {
    for (const e of events.filter((x) => x.seq > lastSeq)) {
      const agent = cy.getElementById(e.agent), task = cy.getElementById(e.task);
      if (agent.empty() || task.empty()) continue;
      if (e.kind === "conflict") {
        const edge = cy.add({ group: "edges", data: { id: `lost-${e.seq}`, source: e.agent, target: e.task }, classes: "lost temp" });
        agent.addClass("flash");
        setTimeout(() => { edge.remove(); agent.removeClass("flash"); }, 3500);
      } else if (e.kind === "claimed") {
        agent.addClass("won");
        setTimeout(() => agent.removeClass("won"), 900);
      }
    }
  }
  lastSeq = top;
}

async function poll() {
  try {
    const r = await fetch(`${$("daemon").value.replace(/\/$/, "")}/graph`, { cache: "no-store" });
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    const g = await r.json();
    setSnapshot(g);
    handleEvents(g.events || []);
    status(`live · ${new Date().toLocaleTimeString()}`);
  } catch (err) {
    status(`daemon unreachable (${err.message}). Start it: python -m cairn serve`, true);
  }
  if (live) timer = setTimeout(poll, 1000);
}

function setLive(on) {
  live = on;
  clearTimeout(timer);
  $("live").classList.toggle("on", on);
  $("live").textContent = on ? "live: connected" : "connect to the daemon";
  $("snap").disabled = on;
  if (on) { lastSeq = null; poll(); }
  else { $("score").style.display = "none"; cy.elements().remove(); loadStatic(); }
}

async function loadStatic() {
  try {
    const r = await fetch($("snap").value);
    if (!r.ok) throw new Error(`${$("snap").value}: HTTP ${r.status}`);
    cy.elements().remove();
    setSnapshot(await r.json());
    status("static snapshot · nothing to install, Relate runs in this tab");
  } catch (err) {
    status(`could not load the snapshot (${err.message}). Serve the folder with: python -m http.server`, true);
  }
}

// ---------- Cypher in the tab ----------
function status(text, isErr = false) {
  $("status").textContent = text;
  $("status").classList.toggle("err", isErr);
}

async function ensureDb() {
  db ??= await openDb();
  if (dbStale) { loadSnapshot(db, snap); dbStale = false; }
  return db;
}

function cell(v) {
  if (v === null || v === undefined) return "";
  if (typeof v === "number") return Number.isInteger(v) ? String(v) : v.toFixed(3);
  return typeof v === "object" ? JSON.stringify(v) : String(v);
}

function clearHits() {
  pullTimers.forEach(clearTimeout);
  $("fall").textContent = "";
  cy.elements().removeClass("hit dim fallen shaken");
}

function highlight(rows) {
  clearHits();
  const ids = new Set();
  const walk = (v) => {
    if (Array.isArray(v)) v.forEach(walk);
    else if (typeof v === "string" && cy.getElementById(v).nonempty()) ids.add(v);
  };
  rows.forEach((r) => Object.values(r).forEach(walk));
  if (!ids.size) return;
  const nodes = cy.nodes().filter((n) => ids.has(n.id()));
  const edges = nodes.edgesWith(nodes).filter((e) => e.data("type") !== "EDITED");
  cy.elements().not(".temp").addClass("dim");
  nodes.union(edges).removeClass("dim").addClass("hit");
}

async function runQuery() {
  if (!snap) return status("graph not loaded yet", true);
  const text = $("cypher").value.trim();
  if (!text) return;
  try {
    const d = await ensureDb();
    const res = exec(d, text);
    const out = $("out");
    if (!res.rows.length) {
      out.innerHTML = `<p class="empty"></p>`;
      out.firstChild.textContent = preset?.empty ?? "No rows.";
    } else {
      const t = document.createElement("table");
      t.innerHTML = "<tr>" + res.columns.map(() => "<th></th>").join("") + "</tr>";
      [...t.querySelectorAll("th")].forEach((th, i) => (th.textContent = res.columns[i]));
      for (const row of res.rows) {
        const tr = t.insertRow();
        res.columns.forEach((c) => (tr.insertCell().textContent = cell(row[c])));
      }
      out.replaceChildren(t);
    }
    highlight(res.rows);
    status(`${res.rows.length} row(s) · ${res.elapsed_ms.toFixed(1)} ms · Relate WASM, in this tab`);
    return res;
  } catch (err) {
    status(`Cypher error: ${err.message}`, true);
  }
}

function usePreset(q) {
  preset = q;
  $("cypher").value = q.cypher;
  return runQuery();
}

// Buttons for the questions that fit the loaded graph: history.json and quotes.json have their own, the race snapshots share the rest.
function showQueries() {
  const snap = ["history.json", "quotes.json"].includes($("snap").value) ? $("snap").value : undefined;
  const fit = QUERIES.filter((q) => q.snap === snap);
  $("queries").replaceChildren(...fit.map((q) => {
    const b = document.createElement("button");
    b.textContent = q.label;
    b.onclick = () => usePreset(q);
    return b;
  }));
  $("cypher").value = fit[0].cypher;
}

// ---------- boot ----------
function boot() {
  $("daemon").value = params.get("daemon") ?? (location.pathname.startsWith("/viewer") ? location.origin : "http://localhost:7800");
  $("cypher").addEventListener("input", () => (preset = null));
  $("cypher").addEventListener("keydown", (e) => { if (e.ctrlKey && e.key === "Enter") runQuery(); });
  $("run").onclick = runQuery;
  $("clear").onclick = clearHits;
  $("live").onclick = () => setLive(!live);
  $("snap").onchange = () => (showQueries(), loadStatic());
  if (params.get("snap")) $("snap").value = params.get("snap");
  showQueries();
  initCy();
  window.addEventListener("error", (e) => { jsErrors.push(e.message); status(`JS error: ${e.message}`, true); });
  window.addEventListener("unhandledrejection", (e) => { jsErrors.push(String(e.reason?.message ?? e.reason)); status(`error: ${e.reason?.message ?? e.reason}`, true); });
  return params.get("live") ? (setLive(true), Promise.resolve()) : loadStatic();
}

// `?selftest=1` runs every ready-made query and writes a verdict into the page; `make proof` reads it with headless Chrome.
async function selftest() {
  const results = [];
  for (const q of QUERIES) {
    const res = await usePreset(q);
    results.push({ id: q.id, rows: res ? res.rows.length : -1 });
  }
  const pre = document.createElement("pre");
  pre.id = "selftest";
  pre.hidden = true;
  pre.textContent = JSON.stringify({ nodes: cy.nodes().length, edges: cy.edges().length, results, errors: jsErrors });
  document.body.append(pre);
}

boot().then(() => (params.get("selftest") ? selftest() : null));
