// `node web/scan-check.mjs [owner/repo ...]` — runs the same scan as web/scan.html, live, then the same Cypher in Relate WASM.
// Unit checks first (parsers, verdicts, imports), so a broken parser fails even when the network is down. Exit 1 on any failure.
import fs from "node:fs";
import assert from "node:assert/strict";
import { openDb, exec } from "./graphdb.js";
import { agentBrief, shareText, scan, load, falls, summary, ran, FALLS_DIRECT, FALLS_CHAIN, parseRepo, parseRequirements, parsePackageJson, parsePyproject, importsOf, verdict } from "./scan-core.js";

assert.deepEqual(parseRepo("https://github.com/psf/requests"), { owner: "psf", repo: "requests" });
assert.deepEqual(parseRepo("psf/requests.git"), { owner: "psf", repo: "requests" });
assert.equal(parseRequirements("Flask==2.0.1  # web\n-r other.txt\nrequests>=2.0\n", "r.txt").map((d) => `${d.name}${d.op}${d.version}`).join(" "), "flask==2.0.1 requests>=2.0");
assert.equal(parsePackageJson('{"dependencies":{"lodash":"^4.17.4","x":"file:../x"}}', "p.json").map((d) => d.name + "@" + d.version).join(), "lodash@4.17.4");
assert.equal(parsePyproject('dependencies = ["fastapi==0.1", "mcp"]\n', "pyproject.toml").length, 2);
assert.deepEqual(importsOf("a/b.py", "import os, yaml as y\nfrom .c import d\nfrom pkg.mod import x\n"), ["os", "yaml", ".c", "pkg.mod"]);
assert.deepEqual(importsOf("a.ts", 'import x from "lodash";\nconst y = require("./y");\nimport "./side";'), ["lodash", "./y", "./side"]);
assert.equal(verdict({ vulns: ["GHSA-1"], version: "1.0", op: "==" }).status, "broken");
assert.equal(verdict({ vulns: [], version: "" }).status, "unpinned");
assert.equal(verdict({ vulns: [], version: "1.0", latest: "3.2" }).status, "drifted");
assert.equal(verdict({ vulns: [], version: "3.0", latest: "3.2" }).status, "holds");
assert.equal(verdict({ vulns: [], version: "1.0", latest: null, unknown: true }).status, "unknown");
const fl = [{ path: "a.py", wave: 1 }, { path: "b.py", wave: 2 }];
const br = agentBrief({ owner: "o", repo: "r" }, { name: "werkzeug", version: "3.1.0", file: "pyproject.toml", eco: "PyPI", why: "8 known vulnerabilities" }, fl);
assert.ok(br.includes("wave 1: a.py") && br.includes("wave 2: b.py") && br.includes("do not touch"));
const sh = shareText({ owner: "o", repo: "r", branch: "main", deps: [1, 2, 3], sourcesRead: 10 }, { stones: [{ id: "P-PyPI:x", status: "broken", files: 4 }], filesStanding: 4 });
assert.ok(sh.includes("Moved: 1 (1 broken, 0 drifted)") && sh.includes("4 of 10") && sh.includes("x under 4 files"));
console.log("unit checks: ok");

const db = await openDb(fs.readFileSync(new URL("./vendor/relate_bg.wasm", import.meta.url)));
// SHARED on a graph with a known answer: x.py imports two moved stones, y.py one moved and one that holds.
const P = (id, status) => ({ id, label: "Premise", props: { id, status } }), A = (path) => ({ id: path, label: "Artifact", props: { path } });
load(db, { snap: { nodes: [P("P-PyPI:a", "broken"), P("P-PyPI:b", "drifted"), P("P-PyPI:c", "holds"), A("x.py"), A("y.py")],
  edges: [["P-PyPI:a", "x.py"], ["P-PyPI:b", "x.py"], ["P-PyPI:a", "y.py"], ["P-PyPI:c", "y.py"]].map(([source, target]) => ({ source, target, type: "JUSTIFIES" })) } });
assert.deepEqual(summary(db).shared.map((x) => [x.path, [...x.stones].sort()]), [["x.py", ["P-PyPI:a", "P-PyPI:b"]]]);
console.log("shared-files check: ok");
let failed = 0;
// CI runners share IPs, so the 60 unauthenticated GitHub calls an hour run out; CI passes its own token.
const token = process.env.GITHUB_TOKEN;
const ghFetch = (url, opts = {}) => token && String(url).startsWith("https://api.github.com/")
  ? fetch(url, { ...opts, headers: { ...opts.headers, Authorization: `Bearer ${token}` } })
  : fetch(url, opts);
for (const target of process.argv.slice(2)) {
  try {
    const r = await scan(target, { fetch: ghFetch, onStep: (s) => console.log("  ·", s) });
    load(db, r);
    ran.length = 0;
    const s = summary(db);
    // The Cypher panel must show real runs: the summary query, then at least one per moved stone, each timed by Relate.
    assert.ok(ran.length >= 1 + s.stones.length, "every read query is logged for the Cypher panel");
    assert.ok(ran.every((x) => Number.isFinite(x.ms) && x.ms >= 0 && Number.isInteger(x.rows)), "each logged query has Relate's timing and a row count");
    // The fast wave walk must give exactly the waves of the single variable-length query it replaced.
    for (const st of s.stones) {
      const ref = new Map(exec(db, FALLS_DIRECT, { p: st.id }).rows.map((x) => [x.path, 1]));
      for (const { path, wave } of exec(db, FALLS_CHAIN, { p: st.id }).rows) if (!ref.has(path) || wave < ref.get(path)) ref.set(path, wave);
      assert.deepEqual(new Map(falls(db, st.id).map((x) => [x.path, x.wave])), ref, `waves of ${st.id} match FALLS_CHAIN`);
    }
    // The Cypher aggregation must name exactly the files that are wave 1 of two or more moved stones.
    const direct = new Map();
    for (const st of s.stones) for (const x of falls(db, st.id)) if (x.wave === 1) direct.set(x.path, (direct.get(x.path) || 0) + 1);
    assert.deepEqual(new Set(s.shared.map((x) => x.path)), new Set([...direct].filter(([, n]) => n > 1).map(([p]) => p)), "shared files match the waves");
    console.log(`  ${s.shared.length} files import two or more moved stones directly`);
    console.log(`${target}: ${r.deps.length} stones, ${s.stones.length} moved, ${s.filesStanding} of ${r.sourcesRead} files stand on them (${r.seconds.toFixed(1)} s)`);
    for (const st of s.stones.slice(0, 5)) {
      const d = r.deps.find((x) => `P-${x.eco}:${x.name}` === st.id);
      const fl = falls(db, st.id);
      console.log(`  ${st.status.padEnd(7)} ${st.id}  ${d.why}  -> ${st.files} files, deepest wave ${Math.max(0, ...fl.map((x) => x.wave))}`);
    }
  } catch (e) {
    failed++;
    console.log(`${target}: FAIL ${e.message}`);
  }
}
process.exit(failed ? 1 : 0);
