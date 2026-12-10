// Cairn viewer: cytoscape draws the graph, Relate WASM answers Cypher in the tab.
// Static mode loads snapshot.json. Live mode polls the daemon's GET /graph every second.
import { openDb, exec, loadSnapshot, QUERIES } from "./graphdb.js";

const $ = (id) => document.getElementById(id);
const params = new URLSearchParams(location.search);
const RED = "#ff4b33", BONE = "#e9e3d3", INK = "#12161b", DIM = "#8b8f92";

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
        : n.label === "Decision" ? n.props.status : "";
      const el = cy.getElementById(n.id);
      if (el.empty()) {
        added++;
        const box = { w: cy.width() || 800, h: cy.height() || 600 };
        cy.add({ group: "nodes", data: { id: n.id, label: n.label, name: display(n) }, classes,
          position: { x: box.w / 2 + (Math.random() - 0.5) * 200, y: box.h / 2 + (Math.random() - 0.5) * 200 } });
      } else {
        el.removeClass("todo claimed done blocked active superseded").addClass(classes); // keep flash/won/hit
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
    `${goal} · ${tasks.filter((t) => t.props.status === "done").length}/${tasks.length} tâches faites · ${s.nodes.length} nœuds, ${s.edges.length} arêtes`;
}

// ---------- live mode: claim outcomes ----------
function handleEvents(events) {
  const won = events.filter((e) => e.kind === "claimed").length;
  const lost = events.filter((e) => e.kind === "conflict").length;
  $("score").style.display = "block";
  $("score").innerHTML = `${won} prises gagnées · <b>${lost} courses perdues</b>`;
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
    status(`daemon injoignable (${err.message}). Lance : python -m cairn serve`, true);
  }
  if (live) timer = setTimeout(poll, 1000);
}

function setLive(on) {
  live = on;
  clearTimeout(timer);
  $("live").classList.toggle("on", on);
  $("live").textContent = on ? "live : connecté" : "se connecter au daemon";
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
    status("instantané statique · aucune installation, Relate tourne dans cet onglet");
  } catch (err) {
    status(`impossible de charger l'instantané (${err.message}). Sers le dossier avec : python -m http.server`, true);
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

function clearHits() { cy.elements().removeClass("hit dim"); }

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
  if (!snap) return status("graphe pas encore chargé", true);
  const text = $("cypher").value.trim();
  if (!text) return;
  try {
    const d = await ensureDb();
    const res = exec(d, text);
    const out = $("out");
    if (!res.rows.length) {
      out.innerHTML = `<p class="empty"></p>`;
      out.firstChild.textContent = preset?.empty ?? "Aucune ligne.";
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
    status(`${res.rows.length} ligne(s) · ${res.elapsed_ms.toFixed(1)} ms · Relate WASM, dans cet onglet`);
    return res;
  } catch (err) {
    status(`erreur Cypher : ${err.message}`, true);
  }
}

function usePreset(q) {
  preset = q;
  $("cypher").value = q.cypher;
  return runQuery();
}

// Buttons for the questions that fit the loaded graph: history.json has its own, the race snapshots share the rest.
function showQueries() {
  const snap = $("snap").value === "history.json" ? "history.json" : undefined;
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
  window.addEventListener("error", (e) => { jsErrors.push(e.message); status(`erreur JS : ${e.message}`, true); });
  window.addEventListener("unhandledrejection", (e) => { jsErrors.push(String(e.reason?.message ?? e.reason)); status(`erreur : ${e.reason?.message ?? e.reason}`, true); });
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
