# Cairn

A shared, transactional context graph for AI agent teams, built on Relate.
Work in progress for the Relate by Neo4j hackathon. This page only states what the repo runs today.

## Try it in 30 seconds, nothing to install

**[enzolaurenceau.github.io/cairn/scan.html](https://enzolaurenceau.github.io/cairn/scan.html)**: paste any public GitHub repo.
Cairn re-checks, live, every dependency the repo states (OSV.dev for known vulnerabilities, PyPI and npm for yanked,
deprecated or 2+ majors behind). Relate, running in the tab as WebAssembly, then follows the imports with Cypher and
shows which files stand on a stone that moved, wave by wave. Example, measured on 11/12/2026: `pallets/flask`,
4 stones moved under 76 of 83 files; werkzeug 3.1.0, the oldest version it allows, has 8 known vulnerabilities and
76 files stand on it, in 4 waves.

From any result you can copy an agent brief for one stone (the observed problem, the files that import it wave by wave, what not to touch, what "done" must prove), its files by wave, a shareable summary whose numbers all come from that scan, or the same result as an image card (shared natively on a phone, downloaded as a PNG elsewhere). Verdicts are tagged *observed* (live registry or OSV answer); waves are tagged *computed* (import graph, not observed failures).

A range like `>=3.1.0` is checked at its lower bound, the oldest version the repo says it accepts, and the page says so.
A dependency with no version is "unpinned", never "broken". `node web/scan-check.mjs owner/repo` runs the same code
outside the browser, after unit checks of the parsers.

## Use case

Coding agents build on facts nobody re-checks: "werkzeug 3.1.0 is fine to depend on", "the store accepts one writer",
"task T-4 is done". When one of those facts moves (a new advisory, a yanked release, a superseded decision), the code
standing on it does not say so. Cairn keeps the facts and what stands on them as a graph, re-checks the facts against
the real sources, and answers the question an engineer asks before letting agents continue: what falls if this moves?
The relationships that matter are the ones a change travels along: a file imports a file, a file stands on a
dependency, a task depends on a task, a decision supports, contradicts or supersedes another.

The graph of how Cairn itself was built is at [enzolaurenceau.github.io/cairn](https://enzolaurenceau.github.io/cairn/).

## Run it

    pip install -e .[dev]
    python -m cairn demo --serve      # seeds a store, starts the daemon, 4 scripted workers race 3 s later
    # open http://localhost:7800/     (live viewer: claimed tasks light up, lost races flash red)

One process owns the store (Relate allows a single writer). Everything else is a client of it:

| Where | What |
|---|---|
| `POST /tools/{name}` | the 8 tools as JSON over HTTP; a lost claim answers 409 and names the winner |
| `/mcp` | the same 8 tools over MCP streamable HTTP: `claim_task`, `release_task`, `complete_task`, `record_decision`, `attach_evidence`, `get_context`, `why`, `whats_blocking` |
| `GET /graph` | nodes, edges and the last claim outcomes, polled every second by the viewer |
| `/viewer/` | `web/`: cytoscape for the picture, Relate WASM for the Cypher |

Port: `CAIRN_PORT` (default 7800). Plug an agent in: `claude mcp add --transport http cairn http://localhost:7800/mcp`.

The viewer also works with no daemon and no install: `python -m http.server --directory web`, then open the page. It loads
a snapshot into Relate WASM and runs the ready-made questions and free Cypher in the tab.

## How it uses Relate

- **Mode: directory**, `data/cairn-store/`, for the daemon. Why: one process writes (Relate allows a single writer) while
  other processes read the same store live with `relate --read-only=live`, and the WAL is fsynced, so a hard kill loses
  nothing (both measured in `scripts/proof.py`).
- **Single file** for handing the graph over: `relate clone` turns the directory into one `cairn.rl` that answers the
  same counts.
- **In memory, in the browser** (Relate WASM 1.6.0): the scanner builds a fresh graph per scan in the tab, and the viewer
  loads a snapshot. Nothing to install. The tab talks only to GitHub (to read the repo's files), OSV, PyPI and npm.
- **What the graph models.** Agent teams: `Agent`, `Task`, `Decision`, `Evidence`, `Artifact`, `Run`, linked by
  `CLAIMED`, `DEPENDS_ON`, `MADE`, `ABOUT`, `SUPPORTS`, `CONTRADICTS`, `SUPERSEDES`, `REFUTES`, `EDITED`, `TOUCHES`,
  `PART_OF`. Decisions and evidence carry 64-dimension vectors (cosine HNSW index) so `get_context` mixes vector search
  with traversal. Scanner: `(:Premise)-[:JUSTIFIES]->(:Artifact)` for a dependency and the files that import it, and
  `(:Artifact)-[:IMPORTS]->(:Artifact)` between files. Cairn walks from a moved stone to every file standing on it, one
  `IMPORTS` hop per wave; `scan-check` proves the waves equal those of the single `IMPORTS*1..5` query it replaced,
  which took 1.5 to 4 s per stone in the tab on flask against a few ms now. The page's Cypher panel prints each query
  Relate ran, with its rows and Relate's own timing. One aggregation (`WITH f, collect(p.id) AS stones WHERE
  size(stones) > 1`) names the files that import two or more moved stones directly, where one fix clears several; on
  flask, 4 files, among them `src/flask/debughelpers.py` on jinja2 and werkzeug. `scan-check` compares it with the waves.

## Where the data lives

`data/cairn-store/` is the committed demo store (41 nodes, 87 relationships). Inspect it without starting anything:

    relate -d data/cairn-store --read-only "MATCH (n) RETURN labels(n), count(*)"
    relate -d data/cairn-store --read-only "MATCH ()-[r]->() RETURN type(r), count(*)"

`web/snapshot.json` is the same graph for the in-browser viewer; `history/` holds the premises and sessions of how
Cairn itself was built.

## Cairn built Cairn: pull a stone, see what falls

Code written by agents stands on decisions, and decisions stand on facts about the tools: "a Relate store accepts a
single writer", observed once, on one version, on one machine. Nobody re-checks those facts. When one stops being true,
nobody knows what falls.

Cairn keeps that pile of stones as a graph, and the first pile it keeps is its own:

    python -m cairn history     # git + history/sessions.json + the decisions of SPIKE.md -> data/cairn-history, web/history.json
    python -m cairn verify      # asks the installed Relate every fact again, dates the verdicts, rebuilds the graph
    python -m cairn what-if P-writer

| Node | Comes from |
|---|---|
| `Premise` | a fact about Relate written in SPIKE.md, with a probe in `cairn/premises.py` that re-checks it (3 have no probe yet and say so) |
| `Decision` | a design decision of SPIKE.md, pointing to its line; `JUSTIFIES` from its premises, `RESTS_ON` the decisions it assumes |
| `Evidence` | the SPIKE.md line, plus the test or commit that backs the decision |
| `Agent` | each agent session that built the repo, with its measured duration, tokens and API-equivalent cost |
| `Artifact` | every file, `EDITED` by the session that wrote it and stamped with the first commit that contains it |

`what-if` follows `JUSTIFIES` then `RESTS_ON*` to list the decisions that fall wave by wave, the files to revisit, the
tests to rerun and the agent work at stake (a session's cost split evenly over the files it wrote: an estimate). The
same Cypher runs in the browser; `tests/test_premises.py` checks that Python and Relate WASM give the same cascade for
every premise.

What `cairn verify` found on 10/12/2026, relate 1.6.0, Windows:
- `P-cli-path` no longer holds: `relate` is now on the PATH, so the `%LOCALAPPDATA%` fallback in `scripts/proof.py` rests on a fact that changed.
- `P-temporal` was stated too strongly in SPIKE.md: `properties(n)` returns a `Temporal` about 9 times out of 10 and a plain `datetime` otherwise. The decision (normalise both) still stands; the premise now says "can".

`history/sessions.json` is a neutral format (`cairn-sessions/1`): one line per agent session with duration, tokens,
cost and files written. Any tool that measures its sessions can write it; Cairn does not need to know how it measured.

## Proof

`make proof` (or `python scripts/proof.py`) runs each Relate feature below on a throwaway store and prints one PASS/FAIL/SKIP line per feature with the numbers it saw.
A step that cannot run on the machine (no Relate CLI, no Chrome) says SKIP, never PASS.

| Claim | Code | Proof line |
|---|---|---|
| Atomic claim: N agents, one task, one winner | `cairn/tasks.py` | "transaction concurrente": 8 HTTP agents at once, 1 winner, 7 conflicts that name the winner. Also `tests/test_race.py` (10 000 randomised races, 0 double claim) |
| MCP server | `cairn/server.py` | "serveur MCP": official MCP client lists the 8 tools and loses a claim |
| Vector `SEARCH` + graph traversal | `cairn/context.py`, `cairn/graph.py` | "SEARCH vectoriel": `get_context` ranks neighbours with a provenance path; a near-duplicate decision is flagged `CONTRADICTS` |
| Live read while the daemon writes | `relate --read-only=live` | "lecture live": Decision count read by a second process grows while the daemon writes |
| Persistence after `kill` | WAL | "persistance après kill": daemon killed hard, the Relate CLI reopens the same node count |
| Directory to single file | `relate clone` | "clone": the `.rl` answers the same count |
| Relate WASM in the browser | `web/graphdb.js`, `web/app.js` | two lines: the same queries under node, then in headless Chrome (no JS error, 41 nodes drawn) |

## Bench

`make bench` (`bench/run_bench.py`, questions in `bench/questions.json`): 12 "why / what led to this" questions on the demo graph after a full run.
Three ways to build the context, same tokenizer (tiktoken cl100k_base). "Found" means every expected fact is in the text sent. No LLM is involved: this measures what is sent and whether the needed facts are in it.

| Method | Tokens sent per question (mean) | Answer found (of 12) |
|---|---|---|
| Dump of the whole graph (41 nodes) | 4 434 | 12 |
| Vector only (5 decisions + 5 evidence) | 381 | 7 |
| Graph + vector (the Cairn tools) | 971 | 12 |

That is 4.6x fewer tokens than the dump on the demo graph, which is small. The dump grows with the history, the tool answers do not.
Adding unrelated synthetic runs (`--pad`, obviously fake text) gives, from `bench/results.txt`: 10 runs, 18.9x fewer tokens and vector-only finds 5 of 12; 50 runs, 76.3x and vector-only finds 3 of 12.
The 10x target is therefore met once the history holds about 10 runs, not on the 41-node demo.

## What was not checked yet

- A session with Claude Code itself. MCP was exercised with the official Python MCP client and with `curl` only.
- Docker.
- The viewer in browsers other than Chrome.

Checked since the first version: a clean clone runs the tests on Linux, macOS and Windows in CI
(`.github/workflows/`), and both pages are served by GitHub Pages.

## Layout

    cairn/      graph.py (store, schema), tasks.py (claim), context.py (get_context), queries.py (why, whats_blocking),
                server.py (HTTP + MCP), agents.py + scenario.py (demo), cli.py
    web/        index.html, app.js (page), graphdb.js (Relate WASM side), vendor/ (Relate WASM 1.6.0, cytoscape 3.33.1), snapshot*.json
    tests/      race, persistence, context, HTTP, MCP        scripts/proof.py        bench/
    data/cairn-store/   the committed demo store: `relate -d data/cairn-store --read-only "MATCH (n) RETURN labels(n), count(*)"`

MIT. Design inspired by an orchestrator the author runs in production; the code is new for this hackathon, the seed data is invented.
