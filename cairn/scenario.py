"""Deterministic seed: "add a rate limiter to an API".

Entirely invented. 1 run, 8 tasks with DEPENDS_ON, 3 agents, 2 prior decisions
and their evidence. No randomness, so the seed gives the same graph every time.
"""

from __future__ import annotations

from cairn.context import attach_evidence, record_decision
from cairn.graph import Graph
from cairn.tasks import ensure_agent

RUN_ID = "R-1"
GOAL = "Add a rate limiter to the public API"

AGENTS = [
    ("A-1", "maintainer", "human"),
    ("A-2", "worker-alpha", "worker"),
    ("A-3", "worker-beta", "worker"),
]

# id, title, priority (1 = first), depends on, files it touches
TASKS = [
    ("T-1", "Define the rate limit policy per plan", 1, [], ["config/limits.yaml"]),
    ("T-2", "Choose the limiting algorithm", 1, [], ["docs/adr-rate-limit.md"]),
    ("T-3", "Choose where the counters live", 1, [], ["docs/adr-rate-limit.md"]),
    ("T-4", "Implement the limiter core", 2, ["T-1", "T-2", "T-3"], ["src/limiter/core.py", "config/limits.yaml"]),
    ("T-5", "Mount the limiter as API middleware", 3, ["T-4"], ["src/api/middleware.py"]),
    ("T-6", "Write unit tests for the limiter", 3, ["T-4"], ["tests/test_limiter.py", "src/limiter/core.py"]),
    ("T-7", "Return 429 responses with rate limit headers", 4, ["T-5"], ["src/api/middleware.py"]),
    ("T-8", "Document the limits for API users", 5, ["T-6", "T-7"], ["docs/rate-limiting.md"]),
]


def seed(g: Graph) -> None:
    def work(run):  # type: ignore[no-untyped-def]
        run("CREATE (:Run {id: $id, goal: $goal, started_at: datetime()})", {"id": RUN_ID, "goal": GOAL})
        for tid, title, prio, deps, files in TASKS:
            run("MATCH (r:Run {id: $r}) CREATE (t:Task {id: $id, title: $title, status: 'todo', "
                "priority: $p, version: 0})-[:PART_OF]->(r)", {"r": RUN_ID, "id": tid, "title": title, "p": prio})
            for f in files:
                run("MATCH (t:Task {id: $id}) MERGE (f:Artifact {path: $p}) CREATE (t)-[:TOUCHES]->(f)",
                    {"id": tid, "p": f})
        for tid, _, _, deps, _ in TASKS:
            for d in deps:
                run("MATCH (t:Task {id: $t}), (d:Task {id: $d}) CREATE (t)-[:DEPENDS_ON]->(d)", {"t": tid, "d": d})

    g.atomic(work)
    for aid, name, kind in AGENTS:
        g.run("MERGE (a:Agent {id: $id}) SET a.name = $name, a.kind = $kind", {"id": aid, "name": name, "kind": kind})

    # Decisions taken before the agents start (by the human maintainer).
    d1 = record_decision(g, "A-1", "T-1", "Rate limit per API key, not per client IP",
                         "Several customers share one NAT gateway, so an IP limit would punish all of them")
    attach_evidence(g, d1["decision"], "log", "logs/gateway-2026-11.log",
                    "37 percent of requests come from 12 NAT gateways shared by several customers")
    d2 = record_decision(g, "A-1", "T-7", "Answer limited requests with HTTP 429 and a Retry-After header",
                         "Standard behaviour that HTTP clients already know how to handle")
    attach_evidence(g, d2["decision"], "url", "https://datatracker.ietf.org/doc/html/rfc6585#section-4",
                    "RFC 6585 section 4 defines status code 429 Too Many Requests and allows a Retry-After header")
