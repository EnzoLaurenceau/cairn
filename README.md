# Cairn

A shared, transactional context graph for AI agent teams, built on Relate.
Work in progress for the Relate by Neo4j hackathon. This page only states what the repo runs today.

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
`snapshot.json` into Relate WASM and runs the six ready-made questions and free Cypher in the tab.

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
- Docker, a clean clone on another machine, GitHub Pages deployment, CI.
- The viewer in browsers other than Chrome.

## Layout

    cairn/      graph.py (store, schema), tasks.py (claim), context.py (get_context), queries.py (why, whats_blocking),
                server.py (HTTP + MCP), agents.py + scenario.py (demo), cli.py
    web/        index.html, app.js (page), graphdb.js (Relate WASM side), vendor/ (Relate WASM 1.6.0, cytoscape 3.33.1), snapshot*.json
    tests/      race, persistence, context, HTTP, MCP        scripts/proof.py        bench/
    data/cairn-store/   the committed demo store: `relate -d data/cairn-store --read-only "MATCH (n) RETURN labels(n), count(*)"`

MIT. Design inspired by an orchestrator the author runs in production; the code is new for this hackathon, the seed data is invented.
