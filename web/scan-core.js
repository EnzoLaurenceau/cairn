// Cairn scan: which facts under a public GitHub repo stopped being true, and which files stand on them.
// No DOM here, so `node web/scan-check.mjs` runs the exact same code as web/scan.html.
// A "stone" is a dependency as the repo states it: "<package> <version> is fine to build on".
// It is re-checked live against OSV.dev (known vulnerabilities), PyPI and npm (yanked, deprecated, majors behind).
import { exec, loadSnapshot } from "./graphdb.js";

const GH = "https://api.github.com/repos/";
const RAW = "https://raw.githubusercontent.com/";
const MAX_SOURCES = 400; // ponytail: big monorepos get their first 400 source files; say so in the result
const SRC = /\.(py|js|mjs|cjs|jsx|ts|tsx)$/;
const SKIP = /(^|\/)(node_modules|vendor|dist|build|\.venv|venv|site-packages|__pycache__|\.next|coverage|tests?\/fixtures)\//;
// import name -> distribution name, only where they differ (the common ones)
const PY_ALIAS = { yaml: "pyyaml", PIL: "pillow", cv2: "opencv-python", sklearn: "scikit-learn", bs4: "beautifulsoup4",
  dateutil: "python-dateutil", jwt: "pyjwt", dotenv: "python-dotenv", OpenSSL: "pyopenssl", Crypto: "pycryptodome",
  google: "protobuf", attr: "attrs", magic: "python-magic", serial: "pyserial", git: "gitpython", jose: "python-jose",
  multipart: "python-multipart", docx: "python-docx", pptx: "python-pptx", relate: "relate-db" };

export function parseRepo(input) {
  const m = String(input).trim().match(/(?:github\.com[/:])?([\w.-]+)\/([\w.-]+?)(?:\.git)?(?:[/#?].*)?$/);
  if (!m) throw new Error("Paste a public GitHub repo, like github.com/owner/name");
  return { owner: m[1], repo: m[2] };
}

const norm = (n) => n.toLowerCase().replace(/[-_.]+/g, "-");

async function getJson(f, url, opts) {
  const r = await f(url, opts);
  if (r.status === 403 || r.status === 429) throw new Error("GitHub rate limit reached for this network (60 calls an hour without sign-in). Try again later.");
  if (r.status === 404 && url.startsWith(GH)) throw new Error("No public repo at that address: check the owner/name spelling. Private repos cannot be scanned.");
  if (!r.ok) throw new Error(`${url.split("?")[0]} answered ${r.status}`);
  return r.json();
}

async function pool(items, n, fn) {
  const out = new Array(items.length);
  let i = 0;
  await Promise.all(Array.from({ length: Math.min(n, items.length) }, async () => {
    while (i < items.length) { const k = i++; out[k] = await fn(items[k], k); }
  }));
  return out;
}

// ---- manifests -> stones -------------------------------------------------
export function parseRequirements(text, file) {
  const out = [];
  for (let line of text.split(/\r?\n/)) {
    line = line.replace(/#.*/, "").trim();
    if (!line || line.startsWith("-")) continue;
    const m = line.match(/^([A-Za-z0-9][\w.-]*)(?:\[[^\]]*\])?\s*(==|~=|>=|<=|>|<|===)?\s*([\w.*+!-]+)?/);
    if (m) out.push({ eco: "PyPI", name: norm(m[1]), op: m[2] || "", version: m[3] || "", file });
  }
  return out;
}

export function parsePyproject(text, file) {
  const out = [];
  // PEP 621 lists: dependencies = [...] and optional-dependencies tables; Poetry: name = "^1.2"
  for (const block of text.matchAll(/^\s*[\w-]*dependencies\s*=\s*\[([\s\S]*?)\]/gm))
    for (const s of block[1].matchAll(/["']([^"']+)["']/g)) out.push(...parseRequirements(s[1], file));
  const poetry = text.match(/\[tool\.poetry\.(?:dev-)?dependencies\]([\s\S]*?)(?:\n\[|$)/);
  if (poetry)
    for (const m of poetry[1].matchAll(/^\s*([A-Za-z0-9][\w.-]*)\s*=\s*["']([^"']+)["']/gm))
      if (m[1].toLowerCase() !== "python") out.push({ eco: "PyPI", name: norm(m[1]), op: m[2].replace(/[\d.*]+.*/, ""), version: (m[2].match(/[\d][\w.]*/) || [""])[0], file });
  return out;
}

export function parsePackageJson(text, file) {
  const j = JSON.parse(text), out = [];
  for (const k of ["dependencies", "devDependencies", "peerDependencies"])
    for (const [name, spec] of Object.entries(j[k] || {})) {
      const v = String(spec).match(/\d+(?:\.\d+){0,2}[\w.-]*/);
      if (v && !/^(file|link|workspace|git|http)/.test(spec)) out.push({ eco: "npm", name, op: String(spec).replace(/\d.*/, ""), version: v[0], file, dev: k !== "dependencies" });
    }
  return out;
}

// ---- live re-check -------------------------------------------------------
const major = (v) => parseInt(String(v).split(".")[0], 10);

async function checkRegistry(f, d) {
  try {
    if (d.eco === "PyPI") {
      const j = await getJson(f, `https://pypi.org/pypi/${encodeURIComponent(d.name)}/json`);
      const files = j.releases?.[d.version] || [];
      return { latest: j.info.version, yanked: files.length > 0 && files.every((x) => x.yanked), deprecated: null };
    }
    const j = await getJson(f, `https://registry.npmjs.org/${d.name.replace("/", "%2F")}`);
    return { latest: j["dist-tags"]?.latest, yanked: false, deprecated: j.versions?.[d.version]?.deprecated || null };
  } catch {
    return { latest: null, unknown: true };
  }
}

async function checkOsv(f, deps) {
  // only deps with a stated version: asking OSV about a bare name returns every vulnerability the package ever had
  const idx = deps.map((d, i) => (d.version ? i : -1)).filter((i) => i >= 0);
  const q = idx.map((i) => ({ package: { name: deps[i].name, ecosystem: deps[i].eco }, version: deps[i].version }));
  const res = [];
  for (let i = 0; i < q.length; i += 500) {
    const j = await getJson(f, "https://api.osv.dev/v1/querybatch", { method: "POST", body: JSON.stringify({ queries: q.slice(i, i + 500) }) });
    res.push(...j.results.map((r) => (r.vulns || []).map((v) => v.id)));
  }
  const out = deps.map(() => []);
  idx.forEach((i, k) => (out[i] = res[k] || []));
  return out;
}

export function verdict(d) {
  // ponytail: an unpinned range is checked at its lower bound, the oldest version the repo says it accepts
  const pinned = !d.op || d.op === "==" || d.op === "===";
  const where = pinned ? d.version : `${d.version}, the oldest version this repo allows (${d.op}${d.version})`;
  if (d.vulns.length) return { status: "broken", why: `${d.vulns.length} known vulnerabilit${d.vulns.length > 1 ? "ies" : "y"} in ${where} (${d.vulns.slice(0, 3).join(", ")}${d.vulns.length > 3 ? ", …" : ""})` };
  if (d.yanked) return { status: "broken", why: `${d.version} was yanked from PyPI` };
  if (d.deprecated) return { status: "broken", why: `${d.version} is deprecated: ${String(d.deprecated).slice(0, 120)}` };
  if (d.latest && d.version && major(d.latest) - major(d.version) >= 2) return { status: "drifted", why: `${d.version} → ${d.latest} today, ${major(d.latest) - major(d.version)} major versions later` };
  if (d.unknown) return { status: "unknown", why: "the registry gave no answer (package not found, or unreachable from here)" };
  if (!d.version) return { status: "unpinned", why: "no version stated: whatever gets installed today is what runs" };
  return { status: "holds", why: d.latest ? `still fine, latest is ${d.latest}` : "still fine" };
}

// ---- sources -> imports --------------------------------------------------
export function importsOf(path, text) {
  const out = new Set();
  if (path.endsWith(".py")) {
    for (const m of text.matchAll(/^\s*(?:from\s+(\.*[\w.]*)\s+import|import\s+([\w.]+(?:\s*,\s*[\w.]+)*))/gm)) {
      for (const name of (m[1] ?? m[2]).split(",")) out.add(name.trim().split(/\s+as\s+/)[0]);
    }
  } else {
    for (const m of text.matchAll(/(?:from\s+|import\s*\(\s*|require\s*\(\s*|^\s*import\s+)["']([^"']+)["']/gm)) out.add(m[1]);
  }
  return [...out].filter(Boolean);
}

function resolveLocal(path, spec, files) {
  if (path.endsWith(".py")) {
    const dir = path.split("/").slice(0, -1);
    let parts;
    if (spec.startsWith(".")) {
      const up = spec.match(/^\.+/)[0].length - 1;
      parts = [...dir.slice(0, dir.length - up), ...spec.replace(/^\.+/, "").split(".").filter(Boolean)];
    } else parts = spec.split(".");
    for (let k = parts.length; k > 0; k--) {
      const base = parts.slice(0, k).join("/");
      for (const root of ["", "src/", ...new Set(dir.map((_, i) => dir.slice(0, i + 1).join("/") + "/"))])
        for (const c of [`${root}${base}.py`, `${root}${base}/__init__.py`]) if (files.has(c)) return c;
    }
    return null;
  }
  if (!spec.startsWith(".")) return null;
  const segs = path.split("/").slice(0, -1);
  for (const s of spec.split("/")) s === ".." ? segs.pop() : s !== "." && segs.push(s);
  const base = segs.join("/");
  for (const ext of ["", ".ts", ".tsx", ".js", ".jsx", ".mjs", "/index.ts", "/index.js", "/index.tsx"]) if (files.has(base + ext)) return base + ext;
  return null;
}

function packageOf(path, spec, stones) {
  if (path.endsWith(".py")) {
    if (spec.startsWith(".")) return null;
    const top = spec.split(".")[0];
    const key = norm(PY_ALIAS[top] || top);
    return stones.has(`PyPI:${key}`) ? `PyPI:${key}` : null;
  }
  if (spec.startsWith(".") || spec.startsWith("/")) return null;
  const name = spec.startsWith("@") ? spec.split("/").slice(0, 2).join("/") : spec.split("/")[0];
  return stones.has(`npm:${name}`) ? `npm:${name}` : null;
}

// ---- the whole scan ------------------------------------------------------
export async function scan(input, { fetch: f = fetch, onStep = () => {} } = {}) {
  const t0 = Date.now();
  const { owner, repo } = parseRepo(input);
  onStep(`Reading ${owner}/${repo}`);
  const meta = await getJson(f, `${GH}${owner}/${repo}`);
  const branch = meta.default_branch;
  const tree = await getJson(f, `${GH}${owner}/${repo}/git/trees/${branch}?recursive=1`);
  const paths = tree.tree.filter((x) => x.type === "blob").map((x) => x.path);
  const files = new Set(paths);
  const raw = (p) => f(`${RAW}${owner}/${repo}/${branch}/${p.split("/").map(encodeURIComponent).join("/")}`).then((r) => (r.ok ? r.text() : ""));

  const manifests = paths.filter((p) => !SKIP.test(p) && /(^|\/)(requirements[\w.-]*\.txt|pyproject\.toml|package\.json)$/.test(p)).slice(0, 12);
  onStep(`Reading ${manifests.length} manifest${manifests.length === 1 ? "" : "s"}`);
  const deps = [], selfNames = [repo];
  for (const [p, text] of await pool(manifests, 6, async (p) => [p, await raw(p)])) {
    const own = p.endsWith("package.json") ? (text.match(/"name"\s*:\s*"([^"]+)"/) || [])[1] : (text.match(/^\s*name\s*=\s*["']([^"']+)["']/m) || [])[1];
    if (own) selfNames.push(own);
    try {
      if (p.endsWith("package.json")) deps.push(...parsePackageJson(text, p));
      else if (p.endsWith("pyproject.toml")) deps.push(...parsePyproject(text, p));
      else deps.push(...parseRequirements(text, p));
    } catch { /* a manifest we cannot parse is skipped, the others still count */ }
  }
  const self = new Set(selfNames.map(norm));
  const uniq = [...new Map(deps.filter((d) => !self.has(norm(d.name))).map((d) => [`${d.eco}:${d.name}`, d])).values()];
  if (!uniq.length) throw new Error(`No requirements.txt, pyproject.toml or package.json with dependencies in ${owner}/${repo}`);

  onStep(`Asking OSV, PyPI and npm about ${uniq.length} dependencies`);
  const [vulns, reg] = await Promise.all([checkOsv(f, uniq), pool(uniq, 10, (d) => checkRegistry(f, d))]);
  uniq.forEach((d, i) => Object.assign(d, { vulns: vulns[i] || [] }, reg[i], verdict({ ...d, vulns: vulns[i] || [], ...reg[i] })));

  const sources = paths.filter((p) => SRC.test(p) && !SKIP.test(p) && !/\.d\.ts$|\.min\.js$/.test(p));
  const read = sources.slice(0, MAX_SOURCES);
  onStep(`Reading imports in ${read.length} source files`);
  const stones = new Map(uniq.map((d) => [`${d.eco}:${d.name}`, d]));
  const texts = await pool(read, 16, raw);

  const nodes = [], edges = [], used = new Set();
  read.forEach((p, i) => {
    nodes.push({ id: p, label: "Artifact", props: { path: p } });
    for (const spec of importsOf(p, texts[i] || "")) {
      const pkg = packageOf(p, spec, stones);
      if (pkg) { used.add(pkg); edges.push({ source: `P-${pkg}`, target: p, type: "JUSTIFIES", props: {} }); continue; }
      const local = resolveLocal(p, spec, files);
      if (local && local !== p && read.includes(local)) edges.push({ source: p, target: local, type: "IMPORTS", props: {} });
    }
  });
  for (const [k, d] of stones)
    nodes.push({ id: `P-${k}`, label: "Premise", props: { id: `P-${k}`, name: d.name, eco: d.eco, version: d.version || "any", latest: d.latest || "", status: d.status, why: d.why, manifest: d.file, used: used.has(k) } });
  const dedup = [...new Map(edges.map((e) => [`${e.source}>${e.type}>${e.target}`, e])).values()];
  return { owner, repo, branch, stars: meta.stargazers_count, snap: { nodes, edges: dedup }, deps: uniq,
    sourcesTotal: sources.length, sourcesRead: read.length, seconds: (Date.now() - t0) / 1000 };
}

// What falls if this stone moved: the files that import it (wave 1), then every file importing those, transitively.
// The path length counts the JUSTIFIES edge, so a file that imports the package directly is wave 1.
export const FALLS_DIRECT = "MATCH (p:Premise {id: $p})-[:JUSTIFIES]->(f:Artifact) RETURN DISTINCT f.path AS path";
// One import hop per wave, from the files already fallen. Same waves as FALLS_CHAIN (scan-check compares them), but the
// variable-length match starts from every file of the repo: 1.5 to 4 s per stone in the tab on flask, this takes ms.
export const FALLS_STEP = "MATCH (g:Artifact)-[:IMPORTS]->(f:Artifact) WHERE f.path IN $frontier RETURN DISTINCT g.path AS path";
export const FALLS_CHAIN = "MATCH chain = (g:Artifact)-[:IMPORTS*1..5]->(f:Artifact)<-[:JUSTIFIES]-(p:Premise {id: $p}) " +
  "RETURN g.path AS path, min(length(chain)) AS wave";

export function load(db, result) { loadSnapshot(db, result.snap); }

// Every read query the page ran, with Relate's own row count and timing, so the Cypher panel shows real runs, not a listing.
export const ran = [];
const q = (db, query, params) => {
  const r = exec(db, query, params);
  ran.push({ query, params, rows: r.rows.length, ms: r.elapsed_ms, cached: r.plan_cache === "hit" });
  return r;
};

export function falls(db, premiseId) {
  const wave = new Map(q(db, FALLS_DIRECT, { p: premiseId }).rows.map((r) => [r.path, 1]));
  let frontier = [...wave.keys()];
  for (let w = 2; w <= 6 && frontier.length; w++) { // wave 6 = 5 import hops, the same bound as FALLS_CHAIN
    frontier = q(db, FALLS_STEP, { frontier }).rows.map((r) => r.path).filter((p) => !wave.has(p));
    frontier.forEach((p) => wave.set(p, w));
  }
  return [...wave].map(([path, w]) => ({ path, wave: w })).sort((a, b) => a.wave - b.wave || a.path.localeCompare(b.path));
}

// Every stone that moved, with how many files stand on it: one Cypher pass, in the tab.
export function summary(db) {
  const moved = q(db, "MATCH (p:Premise) WHERE p.status IN ['broken', 'drifted'] RETURN p.id AS id, p.status AS status ORDER BY status, id").rows;
  const fallen = new Set();
  const stones = moved.map(({ id, status }) => { const fl = falls(db, id); fl.forEach((x) => fallen.add(x.path)); return { id, status, files: fl.length }; });
  return { stones, filesStanding: fallen.size, shared: q(db, SHARED).rows };
}

// Files that import two or more moved stones directly: one fix there touches several stones, so start there.
// Direct imports only (wave 1); scan-check compares it with the waves computed one stone at a time.
export const SHARED = "MATCH (p:Premise)-[:JUSTIFIES]->(f:Artifact) WHERE p.status IN ['broken', 'drifted'] " +
  "WITH f, collect(p.id) AS stones WHERE size(stones) > 1 RETURN f.path AS path, stones ORDER BY size(stones) DESC, path";

// What an operator pastes to an agent: only the files that stand on this stone, and what must be proven before "done".
export function agentBrief(r, d, fl) {
  const byWave = fl.reduce((m, x) => ((m[x.wave] ||= []).push(x.path), m), {});
  return [`Fix: ${d.name} ${d.version || "(no version stated)"} in ${r.owner}/${r.repo} (${d.file})`,
    `Observed (live, ${d.eco} registry / OSV): ${d.why}`,
    `Files that import it, computed by Cairn from the import graph (not observed failures):`,
    ...Object.entries(byWave).map(([w, ps]) => `  wave ${w}: ${ps.join(", ")}`),
    `Constraints: change only ${d.file} and the files listed above; do not touch anything else.`,
    `Done means: the repo's own tests pass, and a rescan shows ${d.name} as "holds".`].join("\n");
}

// The shareable card: every number comes from this scan.
export function shareText(r, s) {
  const broken = s.stones.filter((x) => x.status === "broken").length;
  const top = [...s.stones].sort((a, b) => b.files - a.files)[0];
  return [`CAIRN / REPOSITORY INSPECTION`, `Repository: ${r.owner}/${r.repo} (${r.branch})`,
    `Dependencies re-checked live: ${r.deps.length}`, `Moved: ${s.stones.length} (${broken} broken, ${s.stones.length - broken} drifted)`,
    `Files standing on a moved stone: ${s.filesStanding} of ${r.sourcesRead}`,
    top ? `Biggest: ${top.id.replace(/^P-\w+:/, "")} under ${top.files} files` : `Every stone still holds. Today.`,
    `Scan yours: https://enzolaurenceau.github.io/cairn/scan.html?repo=${r.owner}/${r.repo}`].join("\n");
}
