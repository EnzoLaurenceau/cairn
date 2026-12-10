// Cairn viewer, data side: load snapshot.json into Relate WASM and run Cypher on it.
// No DOM in here, so `node web/check.mjs` can run the exact same code as the page.
import init, { RelateDb } from "./vendor/relate.js";

// `wasm` is only needed outside a browser (node passes the .wasm bytes); a page lets init() fetch it.
export async function openDb(wasm) {
  await init(wasm ? { module_or_path: wasm } : undefined);
  return new RelateDb();
}

export function exec(db, query, params) {
  const env = JSON.parse(db.execute(query, params ? JSON.stringify(params) : null));
  if (env.error) throw new Error(env.error);
  return env; // {columns, rows, stats, elapsed_ms, ...}
}

const keyProp = (label) => (label === "Artifact" ? "path" : "id");
const safe = (s) => {
  if (!/^[A-Za-z_]+$/.test(s)) throw new Error(`unsafe label or type: ${s}`);
  return s;
};

// UNWIND ... CREATE, one statement per label and per (relationship type, endpoint labels).
export function loadSnapshot(db, snap) {
  db.reset();
  const label = new Map(snap.nodes.map((n) => [n.id, n.label]));
  const byLabel = Map.groupBy(snap.nodes, (n) => n.label);
  for (const [l, nodes] of byLabel) {
    exec(db, `UNWIND $rows AS r CREATE (n:${safe(l)}) SET n = r.props`, { rows: nodes.map((n) => ({ props: n.props })) });
  }
  const groups = Map.groupBy(snap.edges, (e) => `${e.type}|${label.get(e.source)}|${label.get(e.target)}`);
  for (const [k, edges] of groups) {
    const [type, sl, tl] = k.split("|");
    exec(
      db,
      `UNWIND $rows AS r MATCH (a:${safe(sl)} {${keyProp(sl)}: r.s}), (b:${safe(tl)} {${keyProp(tl)}: r.t}) ` +
        `CREATE (a)-[x:${safe(type)}]->(b) SET x = r.props`,
      { rows: edges.map((e) => ({ s: e.source, t: e.target, props: e.props || {} })) },
    );
  }
}

// "What if this premise stopped being true?" Same Cypher as cairn/queries.py:what_if, run in the tab.
const FALLS = "MATCH path = (:Premise {id: $p})-[:JUSTIFIES]->(:Decision)<-[:RESTS_ON*0..6]-(d:Decision) ";
export const WHAT_IF = {
  decisions: FALLS + "RETURN d.id AS id, d.summary AS summary, min(length(path)) AS wave ORDER BY wave, id",
  files: FALLS + "MATCH (d)-[:ABOUT]->(f:Artifact) RETURN DISTINCT f.path AS path ORDER BY path",
  tests: FALLS + "MATCH (e:Evidence {kind: 'test'})-[:SUPPORTS]->(d) RETURN DISTINCT e.uri AS uri ORDER BY uri",
  work:
    "MATCH (s:Agent {measured: true})-[:EDITED]->(f:Artifact) WHERE f.path IN $files " +
    "WITH s, count(DISTINCT f) AS hit MATCH (s)-[:EDITED]->(w:Artifact) WITH s, hit, count(DISTINCT w) AS written " +
    "RETURN s.id AS id, s.name AS session, s.api_eur * hit / written AS eur, s.wall_s * hit / written AS seconds " +
    "ORDER BY eur DESC",
};

export function whatIf(db, premise) {
  const decisions = exec(db, WHAT_IF.decisions, { p: premise }).rows;
  const files = exec(db, WHAT_IF.files, { p: premise }).rows.map((r) => r.path);
  const tests = exec(db, WHAT_IF.tests, { p: premise }).rows.map((r) => r.uri);
  const work = files.length ? exec(db, WHAT_IF.work, { files }).rows : [];
  const eur = work.reduce((a, w) => a + w.eur, 0);
  const minutes = work.reduce((a, w) => a + w.seconds, 0) / 60;
  return { premise, decisions, files, tests, work, eur, minutes };
}

// The six ready-made questions. Editable in the page: the text shown is the text that runs.
export const QUERIES = [
  {
    id: "who",
    label: "qui travaille sur quoi",
    empty: "Aucune tâche prise pour l'instant.",
    cypher:
      "MATCH (a:Agent)-[:CLAIMED]->(t:Task)\n" +
      "RETURN a.name AS agent, t.id AS task, t.title AS title, t.status AS status\n" +
      "ORDER BY task",
  },
  {
    id: "why",
    label: "pourquoi ce fichier",
    empty: "Aucune décision sur ce fichier (change le chemin dans la requête).",
    cypher:
      "MATCH (d:Decision)-[:ABOUT]->(f:Artifact {path: 'src/limiter/core.py'})\n" +
      "OPTIONAL MATCH (a:Agent)-[:MADE]->(d)\n" +
      "OPTIONAL MATCH (e:Evidence)-[r:SUPPORTS|REFUTES]->(d)\n" +
      "RETURN d.id AS decision, d.summary AS summary, d.status AS status, a.name AS by,\n" +
      "       type(r) AS proof, e.excerpt AS excerpt\n" +
      "ORDER BY decision",
  },
  {
    id: "blocked",
    label: "tâches bloquées",
    empty: "Aucune tâche bloquée : tout ce qui est à faire est prenable. Charge « course en cours » pour voir des blocages.",
    cypher:
      "MATCH (t:Task {status: 'todo'})-[:DEPENDS_ON]->(d:Task)\n" +
      "WHERE d.status <> 'done'\n" +
      "RETURN t.id AS task, t.title AS title, collect(d.id) AS waits_for\n" +
      "ORDER BY task",
  },
  {
    id: "conflicts",
    label: "décisions en conflit",
    empty: "Aucune contradiction détectée dans ce graphe.",
    cypher:
      "MATCH (x:Decision)-[c:CONTRADICTS]->(y:Decision)\n" +
      "MATCH (a:Agent)-[:MADE]->(x)\n" +
      "MATCH (b:Agent)-[:MADE]->(y)\n" +
      "RETURN x.id AS new_decision, x.summary AS says, a.name AS by,\n" +
      "       y.id AS old_decision, y.summary AS but, b.name AS earlier, c.score AS cosine",
  },
  {
    id: "proof",
    label: "chemin tâche → preuve",
    empty: "Pas de preuve attachée à cette tâche (change l'id dans la requête).",
    cypher:
      "MATCH p = (t:Task {id: 'T-4'})<-[:ABOUT]-(d:Decision)<-[r:SUPPORTS|REFUTES]-(e:Evidence)\n" +
      "RETURN [n IN nodes(p) | n.id] AS path, type(r) AS proof, e.kind AS kind, e.uri AS uri, e.excerpt AS excerpt",
  },
  {
    id: "context",
    label: "contexte de T-5",
    empty: "Rien autour de cette tâche.",
    cypher:
      "MATCH (t:Task {id: 'T-5'})-[:DEPENDS_ON*0..3]->(n:Task)\n" +
      "OPTIONAL MATCH (d:Decision {status: 'active'})-[:ABOUT]->(n)\n" +
      "RETURN n.id AS task, n.title AS title, n.status AS status, collect(d.summary) AS decisions\n" +
      "ORDER BY task",
  },
  // Questions about history.json: the real graph of how this repo was built (`cairn history`).
  {
    id: "h-why",
    snap: "history.json",
    label: "pourquoi server.py existe",
    empty: "Aucune décision sur ce fichier (change le chemin dans la requête).",
    cypher:
      "MATCH (d:Decision)-[:ABOUT]->(f:Artifact {path: 'cairn/server.py'})\n" +
      "OPTIONAL MATCH (a:Agent)-[:MADE]->(d)\n" +
      "OPTIONAL MATCH (e:Evidence)-[:SUPPORTS]->(d)\n" +
      "RETURN d.summary AS decision, d.rationale AS because, a.name AS by, collect(e.kind + ' ' + e.uri) AS proof\n" +
      "ORDER BY decision",
  },
  {
    id: "h-who",
    snap: "history.json",
    label: "qui a écrit quel fichier",
    empty: "Aucune écriture enregistrée.",
    cypher:
      "MATCH (a:Agent)-[e:EDITED]->(f:Artifact)\n" +
      "RETURN f.path AS file, a.name AS written_by, e.rev AS first_commit\n" +
      "ORDER BY file",
  },
  {
    id: "h-cost",
    snap: "history.json",
    label: "ce que chaque session a coûté",
    empty: "Aucune session mesurée.",
    cypher:
      "MATCH (a:Agent {measured: true})-[:CLAIMED]->(t:Task)\n" +
      "OPTIONAL MATCH (a)-[:EDITED]->(f:Artifact)\n" +
      "RETURN a.name AS session, t.title AS task, a.wall_s AS seconds, a.tokens AS tokens,\n" +
      "       a.api_eur AS api_eur, a.command_errors AS failed_commands, count(f) AS files\n" +
      "ORDER BY api_eur DESC",
  },
  {
    id: "h-unproven",
    snap: "history.json",
    label: "jamais prouvé par un test",
    empty: "Chaque décision a un test ou un commit derrière elle.",
    cypher:
      "MATCH (d:Decision)-[:ABOUT]->(f:Artifact)\n" +
      "WHERE NOT EXISTS { MATCH (e:Evidence)-[:SUPPORTS]->(d) WHERE e.kind IN ['test', 'commit'] }\n" +
      "RETURN d.summary AS decision, collect(f.path) AS files",
  },
];
