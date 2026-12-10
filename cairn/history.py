"""`cairn history`: the real story of how this repo was built, as a Cairn graph.

Three public inputs, nothing invented:
- git: commits and the files each one changed;
- history/sessions.json: one line per agent session (duration, tokens, cost,
  files written), in the neutral `cairn-sessions/1` format. Any tool that
  measures its sessions can write it; Cairn does not care how it was measured;
- DECISIONS below: the design decisions written in SPIKE.md while building,
  each with the line it comes from and the proof that backs it.

Same schema as the live daemon (Agent, Task, Decision, Evidence, Artifact), so
`why`, `get_context` and the viewer work on it unchanged.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from cairn.context import attach_evidence, record_decision
from cairn.graph import Graph

ROOT = Path(__file__).resolve().parent.parent
RUN_ID = "R-cairn"
HUMAN = "A-enzo"
SPIKE_AGENT = "A-spike"  # the spike session left a report (SPIKE.md) but no measurement

# Files that are generated or vendored, not written by anyone: kept out of the story.
_SKIP = ("node_modules/", "spike-store", "data/", "web/vendor/", ".relate", "cairn.egg-info/")

# Where work was briefed. The task id is what `why` and the viewer show.
TASKS = {
    "PLAN": ("T-plan", "Write the battle plan", "PLAN.md"),
    "SPIKE": ("T-spike", "Check what Relate can do (8 tests)", "SPIKE.md"),
    "BUILD-0.md": ("T-core", "Build the core: graph, atomic claim, context", "BUILD-0.md"),
    "BUILD-1.md": ("T-daemon", "Build the daemon (HTTP + MCP) and the browser viewer", "BUILD-1.md"),
}

# (summary, rationale, who, task, files, spike marker, proof)
# `spike marker` is a phrase of SPIKE.md: the evidence points to its line number.
# `proof` is (kind, uri, excerpt) for a test or commit that backs the decision.
DECISIONS: list[tuple[str, str, str, str, list[str], str, tuple[str, str, str] | None]] = [
    ("One daemon owns the store; every agent is a client over HTTP or MCP",
     "Relate allows a single writer: in the spike, 19 of 20 connections to one store were refused",
     SPIKE_AGENT, "T-spike", ["cairn/server.py", "cairn/graph.py"], "un seul writer",
     ("commit", "82da110", "feat: daemon HTTP+MCP, viewer WASM live, make proof, make bench")),
    ("Claim a task with one atomic Cypher statement; a loser gets 0 rows and the winner's name",
     "With the single writer, the atomic claim gave exactly 1 winner out of 20 in the spike",
     SPIKE_AGENT, "T-spike", ["cairn/tasks.py", "cairn/server.py"], "exactement 1 gagnant",
     ("test", "tests/test_race.py", "0 double claims over 10,000 interleavings (commit 9d38b4c)")),
    ("Transactions through db.autocommit = False, then commit or rollback",
     "Cypher has no BEGIN or ROLLBACK, and autocommit is an attribute, not a method",
     SPIKE_AGENT, "T-spike", ["cairn/graph.py"], "attribut booléen",
     ("test", "tests/test_persist.py", "committed writes and claims are still there after close and reopen")),
    ("Always name vector indexes",
     "An unnamed vector index is created but cannot be queried by name",
     SPIKE_AGENT, "T-spike", ["cairn/graph.py"], "sans nom marche", None),
    ("Graph owns one dedicated thread that holds the only connection",
     "Relate connections are thread-affine: sharing one across threads fails even behind a lock",
     "f45b259c", "T-core", ["cairn/graph.py"], "connexion partagée entre threads",
     ("commit", "e714c8f", "feat: coeur Cairn (graph, claim atomique, contexte, workers, CLI) + tests")),
    ("Build context from graph neighbours first, then a vector top-K in the same query",
     "A WHERE after SEARCH ... SCORE is a pre-filter, so one statement gives the top-K among neighbours",
     "f45b259c", "T-core", ["cairn/context.py"], "pré-filtre",
     ("test", "tests/test_context.py", "test_top_k_is_limited_to_the_neighbourhood")),
    ("Turn Temporal values into ISO text before JSON",
     "properties(n) returns Temporal objects that json.dumps cannot encode",
     "f45b259c", "T-core", ["cairn/graph.py"], "Temporal", None),
    ("Mount the MCP app last and start its session manager in FastAPI's lifespan",
     "Otherwise /mcp answers with a 307 redirect, and a mounted app's lifespan never runs",
     "d16c7609", "T-daemon", ["cairn/server.py"], "se monte en dernier",
     ("test", "tests/test_mcp.py", "the official MCP client lists the tools, then runs a claim race and get_context")),
    ("Run the synchronous MCP tools in asyncio.to_thread",
     "They run inside the event loop and would block it while the database thread answers",
     "d16c7609", "T-daemon", ["cairn/server.py"], "to_thread", None),
    ("Load a snapshot in the browser with UNWIND, grouped by label in JavaScript",
     "Labels and relationship types cannot be query parameters in Relate WASM",
     "d16c7609", "T-daemon", ["web/graphdb.js"], "UNWIND",
     ("commit", "82da110", "viewer runs the ready-made questions in headless Chrome (make proof)")),
    ("Look for the relate CLI in %LOCALAPPDATA% as well as on the PATH",
     "The Windows installer does not put relate on the PATH",
     "d16c7609", "T-daemon", ["scripts/proof.py"], "LOCALAPPDATA", None),
]


# What each decision stands on, by its position in DECISIONS (0-based).
# JUSTIFIES: the facts about the tools it assumes. RESTS_ON: the earlier decisions it assumes.
# A decision stands only while ALL of them hold (a conjunction, as in a justification-based TMS).
JUSTIFIED_BY = {0: ["P-writer"], 1: ["P-atomic"], 2: ["P-nobegin"], 3: ["P-index-name"], 4: ["P-thread"],
                5: ["P-prefilter"], 6: ["P-temporal"], 7: ["P-mcp-mount"], 9: ["P-wasm-labels"], 10: ["P-cli-path"]}
RESTS_ON = {1: [0], 7: [0], 8: [4], 5: [3]}  # claim needs the daemon; to_thread exists because Graph blocks; ...


def _add_premises(g: Graph, root: Path, decision_ids: list[str]) -> None:
    """Premise nodes (with the last `cairn verify` verdict, if any) and what rests on them."""
    from cairn.premises import PREMISES

    verdicts: dict[str, Any] = {}
    vfile = root / "history" / "premises.json"
    if vfile.exists():
        v = json.loads(vfile.read_text(encoding="utf-8"))
        verdicts = {r["id"]: {**r, "checked_at": v["checked_at"], "relate": v["relate"]} for r in v["results"]}

    def work(run):  # type: ignore[no-untyped-def]
        for p in PREMISES:
            n, _ = _spike_line(p.spike_marker)
            r = verdicts.get(p.id, {})
            run("CREATE (:Premise {id: $id, statement: $s, source: $src, probed: $probed, status: $st, "
                "observed: $obs, checked_at: $at, relate: $rel})",
                {"id": p.id, "s": p.statement, "src": f"SPIKE.md#L{n}", "probed": p.probe is not None,
                 "st": r.get("status", "unprobed" if p.probe is None else "unchecked"), "obs": r.get("observed"),
                 "at": r.get("checked_at"), "rel": r.get("relate")})
        for i, prems in JUSTIFIED_BY.items():
            for pid in prems:
                run("MATCH (p:Premise {id: $p}), (d:Decision {id: $d}) CREATE (p)-[:JUSTIFIES]->(d)",
                    {"p": pid, "d": decision_ids[i]})
        for i, deps in RESTS_ON.items():
            for j in deps:
                run("MATCH (d:Decision {id: $d}), (e:Decision {id: $e}) CREATE (d)-[:RESTS_ON]->(e)",
                    {"d": decision_ids[i], "e": decision_ids[j]})

    g.atomic(work)


def git_commits(root: Path) -> list[dict[str, Any]]:
    """Oldest first: hash, author, ISO date, subject, files changed (generated files left out)."""
    out = subprocess.run(["git", "-C", str(root), "log", "--reverse", "--format=@@%h|%an|%aI|%s", "--name-only"],
                         capture_output=True, text=True, encoding="utf-8", check=True).stdout
    commits: list[dict[str, Any]] = []
    for line in out.splitlines():
        if line.startswith("@@"):
            h, author, at, subject = line[2:].split("|", 3)
            commits.append({"hash": h, "author": author, "at": at, "subject": subject, "files": []})
        elif line.strip() and commits and not any(s in line for s in _SKIP):
            commits[-1]["files"].append(line.strip())
    return commits


def _spike_line(marker: str) -> tuple[int, str]:
    for n, line in enumerate((ROOT / "SPIKE.md").read_text(encoding="utf-8").splitlines(), 1):
        if marker in line:
            return n, line.lstrip("- ").strip()
    raise ValueError(f"SPIKE.md no longer contains {marker!r}: update DECISIONS")


def build(g: Graph, root: Path = ROOT) -> dict[str, int]:
    sessions = json.loads((root / "history" / "sessions.json").read_text(encoding="utf-8"))["sessions"]
    commits = git_commits(root)

    def first_commit_with(path: str, after: str) -> str | None:
        return next((c["hash"] for c in commits if c["at"] >= after and path in c["files"]), None)

    def work(run):  # type: ignore[no-untyped-def]
        run("CREATE (:Run {id: $id, goal: $goal})", {"id": RUN_ID, "goal": "Build Cairn for the Relate by Neo4j hackathon"})
        # git only says who committed, not who wrote: the name says exactly that.
        run("CREATE (:Agent {id: $id, name: 'Enzo (git author)', kind: 'human'})", {"id": HUMAN})
        run("CREATE (:Agent {id: $id, name: 'spike session', kind: 'agent', measured: false})", {"id": SPIKE_AGENT})
        for key, (tid, title, brief) in TASKS.items():
            run("MATCH (r:Run {id: $r}) CREATE (t:Task {id: $id, title: $title, brief: $brief, status: 'done', "
                "priority: 1, version: 1})-[:PART_OF]->(r)", {"r": RUN_ID, "id": tid, "title": title, "brief": brief})
            run("MATCH (t:Task {id: $id}) MERGE (f:Artifact {path: $p}) CREATE (t)-[:TOUCHES]->(f)", {"id": tid, "p": brief})
        run("MATCH (a:Agent {id: $a}), (t:Task {id: 'T-spike'}) CREATE (a)-[:CLAIMED {at: datetime()}]->(t)",
            {"a": SPIKE_AGENT})
        for s in sessions:
            aid = f"A-{s['id']}"
            props = {k: s[k] for k in ("name", "model", "started_at", "wall_s", "model_s", "tool_s", "tokens",
                                       "requests", "commands", "command_errors", "api_eur")}
            run("CREATE (a:Agent {id: $id}) SET a += $p, a.kind = 'agent', a.measured = true", {"id": aid, "p": props})
            tid = TASKS.get(s.get("brief") or "PLAN")[0]
            run("MATCH (a:Agent {id: $a}), (t:Task {id: $t}) CREATE (a)-[:CLAIMED {at: datetime($at)}]->(t)",
                {"a": aid, "t": tid, "at": s["started_at"]})
            for path in s["files_written"]:
                rev = first_commit_with(path, s["started_at"])
                run("MATCH (a:Agent {id: $a}), (t:Task {id: $t}) MERGE (f:Artifact {path: $p}) "
                    "MERGE (t)-[:TOUCHES]->(f) CREATE (a)-[:EDITED {rev: $rev, at: datetime($at)}]->(f)",
                    {"a": aid, "t": tid, "p": path, "rev": rev, "at": s["ended_at"]})
        # Files that reached git without a measured session: credited to the commit's author.
        edited = {r["p"] for r in run("MATCH (:Agent)-[:EDITED]->(f:Artifact) RETURN f.path AS p")}
        for c in commits:
            for path in c["files"]:
                if path not in edited:
                    edited.add(path)
                    run("MATCH (a:Agent {id: $a}) MERGE (f:Artifact {path: $p}) "
                        "CREATE (a)-[:EDITED {rev: $rev, at: datetime($at), note: $s}]->(f)",
                        {"a": HUMAN, "p": path, "rev": c["hash"], "at": c["at"], "s": c["subject"]})

    g.atomic(work)

    ids = []
    for summary, rationale, who, task, files, marker, proof in DECISIONS:
        agent = who if who.startswith("A-") else f"A-{who}"
        d = record_decision(g, agent, task, summary, rationale, artifact=files[0])["decision"]
        ids.append(d)
        for extra in files[1:]:
            g.run("MATCH (d:Decision {id: $d}) MERGE (f:Artifact {path: $p}) CREATE (d)-[:ABOUT]->(f)", {"d": d, "p": extra})
        n, line = _spike_line(marker)
        attach_evidence(g, d, "report", f"SPIKE.md#L{n}", line[:280])
        if proof:
            attach_evidence(g, d, *proof)

    _add_premises(g, root, ids)
    counts = g.run("MATCH (n) RETURN labels(n)[0] AS label, count(*) AS n ORDER BY label")
    return {r["label"]: r["n"] for r in counts}
