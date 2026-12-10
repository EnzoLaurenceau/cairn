// `node web/check.mjs [snapshot.json]` — loads the snapshot into Relate WASM (same code as the page),
// checks node/edge counts against the snapshot, runs the six ready-made queries. Exit 1 on any failure.
import fs from "node:fs";
import { openDb, exec, loadSnapshot, QUERIES, whatIf } from "./graphdb.js";

const file = process.argv[2] || new URL("./snapshot.json", import.meta.url);
const snap = JSON.parse(fs.readFileSync(file, "utf8"));
const db = await openDb(fs.readFileSync(new URL("./vendor/relate_bg.wasm", import.meta.url)));
loadSnapshot(db, snap);

let bad = 0;
const fail = (m) => { bad++; console.log("FAIL", m); };
const n = exec(db, "MATCH (n) RETURN count(n) AS c").rows[0].c;
const e = exec(db, "MATCH ()-[r]->() RETURN count(r) AS c").rows[0].c;
console.log(`wasm graph: ${n} nodes, ${e} edges (snapshot: ${snap.nodes.length}, ${snap.edges.length})`);
if (n !== snap.nodes.length) fail("node count differs from the snapshot");
if (e !== snap.edges.length) fail("edge count differs from the snapshot");
for (const q of QUERIES) {
  try {
    const r = exec(db, q.cypher);
    console.log(`  ${r.rows.length > 0 ? "ok  " : "none"} ${q.label}: ${r.rows.length} rows, ${r.elapsed_ms.toFixed(1)} ms`);
  } catch (err) {
    fail(`${q.label}: ${err.message}`);
  }
}
// On a history snapshot: the cascade of every premise, as one JSON line tests/test_premises.py compares with Python.
const premises = snap.nodes.filter((x) => x.label === "Premise").map((x) => x.id);
if (premises.length) {
  const all = {};
  for (const p of premises) {
    try {
      const w = whatIf(db, p);
      all[p] = { decisions: w.decisions.map((d) => [d.id, d.wave]), files: w.files, tests: w.tests, eur: Math.round(w.eur * 100) / 100 };
    } catch (err) {
      fail(`what-if ${p}: ${err.message}`);
    }
  }
  console.log("WHATIF " + JSON.stringify(all));
}
process.exit(bad ? 1 : 0);
