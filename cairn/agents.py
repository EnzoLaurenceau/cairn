"""Scripted workers for the demo: real Relate calls, simulated LLM.

Workers are threads in ONE process sharing ONE `Graph`. Relate allows a single
writer per store and thread-affine connections (SPIKE.md), so `Graph` serializes
every call on its own thread. The race is real: all workers go for the same
ready task, one claim wins and the others get a `conflict` naming the winner.
"""

from __future__ import annotations

import threading
import time
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Callable

from cairn.context import attach_evidence, get_context, record_decision
from cairn.graph import Graph
from cairn.tasks import claim_task, complete_task, ensure_agent, record_edit

# What each task's worker "decides" and "proves". (summary, rationale, artifact, supersedes_task)
# and (kind, uri, excerpt, supports). The LLM is simulated; the graph calls are real.
WORK: dict[str, dict[str, Any]] = {
    "T-1": {
        "decisions": [("Allow 100 requests per minute per API key",
                       "p95 usage is 62 requests per minute, 100 leaves headroom", "config/limits.yaml", None)],
        "evidence": [("log", "logs/gateway-2026-11.log", "p95 usage is 62 requests per minute per API key", True)],
    },
    "T-2": {
        "decisions": [("Use a token bucket so clients can burst after reconnecting",
                       "A fixed window would reject the burst clients send after a reconnect",
                       "docs/adr-rate-limit.md", None)],
        "evidence": [("test", "tests/bench_bucket.py::test_burst", "burst of 20 requests accepted, request 21 rejected", True)],
    },
    "T-3": {
        "decisions": [("Keep the rate limit counters per API key in Redis with a fixed window expiry",
                       "All API instances must count the same requests", "docs/adr-rate-limit.md", None)],
        "evidence": [("diff", "docs/adr-rate-limit.md", "adds the storage section: INCR plus EXPIRE on key rl:{api_key}", True)],
    },
    "T-4": {
        "decisions": [
            ("Keep the rate limit counters per API key in process memory with a fixed window expiry",
             "Avoids a Redis round trip on every request", "src/limiter/core.py", None),
            ("Allow 100 requests per minute per API key with a burst of 20",
             "The token bucket from T-2 needs a burst size", "config/limits.yaml", "T-1"),
        ],
        "evidence": [("test", "tests/test_limiter.py::test_two_instances",
                      "two API instances each allow 100 requests, so the real limit is 200", False)],
    },
    "T-5": {
        "decisions": [("Mount the limiter as middleware before authentication",
                       "Rejects abusive traffic before it costs a database lookup", "src/api/middleware.py", None)],
        "evidence": [("diff", "src/api/middleware.py", "limiter registered first in the middleware chain", True)],
    },
    "T-6": {
        "decisions": [("Test the limiter with a fake clock instead of sleeping",
                       "Keeps the suite fast and removes timing flakiness", "tests/test_limiter.py", None)],
        "evidence": [("test", "tests/test_limiter.py", "12 passed in 0.4s with the fake clock", True)],
    },
    "T-7": {
        "decisions": [("Add an X-RateLimit-Remaining header to every response",
                       "Clients can slow down before they hit the limit", "src/api/middleware.py", None)],
        "evidence": [("log", "logs/staging-curl.txt", "response carries X-RateLimit-Remaining: 99", True)],
    },
    "T-8": {
        "decisions": [("Document the limits with one curl example per plan",
                       "Users copy examples before reading prose", "docs/rate-limiting.md", None)],
        "evidence": [("diff", "docs/rate-limiting.md", "adds a table of limits and three curl examples", True)],
    },
}

EXTRA_WORKERS = [("A-4", "worker-gamma"), ("A-5", "worker-delta")]

_READY = ("MATCH (t:Task) WHERE t.status = 'todo' "
          "AND NOT EXISTS { (t)-[:DEPENDS_ON]->(d:Task) WHERE d.status <> 'done' } "
          "RETURN t.id AS id ORDER BY t.priority, t.id")


@dataclass
class Stats:
    won: Counter = field(default_factory=Counter)  # agent id -> tasks claimed
    conflicts: Counter = field(default_factory=Counter)  # reason -> count
    losers: Counter = field(default_factory=Counter)  # agent id -> conflicts received
    decisions: int = 0
    contradictions: list[dict[str, Any]] = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)


def _worker(g: Graph, agent_id: str, stats: Stats, work_s: float, deadline: float,
            claim: Callable[[str, str], dict[str, Any]], work: dict[str, dict[str, Any]]) -> None:
    while time.monotonic() < deadline:
        ready = [r["id"] for r in g.run(_READY)]
        if not g.run("MATCH (t:Task) WHERE t.status <> 'done' RETURN t.id AS id LIMIT 1"):
            return
        for tid in ready:
            res = claim(agent_id, tid)
            with stats.lock:
                if res["status"] == "claimed":
                    stats.won[agent_id] += 1
                else:
                    stats.conflicts[res["reason"]] += 1
                    stats.losers[agent_id] += 1
            if res["status"] == "claimed":
                _do_task(g, agent_id, tid, stats, work_s, work)
                break
        else:
            time.sleep(max(0.002, work_s / 10))  # nothing ready for us: let the holders finish (slower demos, fewer retries)
    raise TimeoutError(f"{agent_id}: tasks still open after the deadline")


def _do_task(g: Graph, agent_id: str, tid: str, stats: Stats, work_s: float,
             work: dict[str, dict[str, Any]] | None = None) -> None:
    get_context(g, tid)  # what a real agent reads before it starts
    time.sleep(work_s)
    script = (work or WORK)[tid]
    last = None
    for summary, rationale, artifact, sup_task in script["decisions"]:
        sup = None
        if sup_task:
            rows = g.run("MATCH (d:Decision {status: 'active'})-[:ABOUT]->(:Task {id: $t}) "
                         "RETURN d.id AS id ORDER BY id DESC LIMIT 1", {"t": sup_task})
            sup = rows[0]["id"] if rows else None
        res = record_decision(g, agent_id, tid, summary, rationale, artifact, sup)
        last = last or res["decision"]
        with stats.lock:
            stats.decisions += 1
            stats.contradictions += [{"by": agent_id, "task": tid, "decision": res["decision"], **c}
                                     for c in res["contradicts"]]
    for kind, uri, excerpt, supports in script["evidence"]:
        # the evidence belongs to the first decision of the task (the one it was written for)
        attach_evidence(g, last, kind, uri, excerpt, supports)
    for pid in script.get("premises", []):  # the facts this decision rests on: what `whatIf` follows
        g.run("MATCH (p:Premise {id: $p}), (d:Decision {id: $d}) CREATE (p)-[:JUSTIFIES]->(d)", {"p": pid, "d": last})
    for r in g.run("MATCH (:Task {id: $t})-[:TOUCHES]->(f:Artifact) RETURN f.path AS p ORDER BY p", {"t": tid}):
        record_edit(g, agent_id, r["p"])
    complete_task(g, agent_id, tid)


def run_workers(g: Graph, worker_ids: list[str] | None = None, work_s: float = 0.005,
                timeout_s: float = 60.0, claim: Callable[[str, str], dict[str, Any]] | None = None,
                work: dict[str, dict[str, Any]] | None = None,
                extra: list[tuple[str, str]] | None = None) -> Stats:
    """Start the workers, wait for the run to finish, return the race counters.

    `claim(agent_id, task_id)` defaults to the core claim; `cairn demo --serve` passes the server's
    tool so that every claim outcome also lands in the live event feed."""
    claim = claim or (lambda aid, tid: claim_task(g, aid, tid))
    extra = extra or EXTRA_WORKERS
    for aid, name in extra:
        ensure_agent(g, aid, name, "worker")
    ids = worker_ids or ["A-2", "A-3", *[a for a, _ in extra]]
    stats = Stats()
    deadline = time.monotonic() + timeout_s
    errors: list[BaseException] = []

    def guarded(aid: str) -> None:
        try:
            _worker(g, aid, stats, work_s, deadline, claim, work or WORK)
        except BaseException as exc:  # surfaced after join
            errors.append(exc)

    threads = [threading.Thread(target=guarded, args=(aid,), name=aid) for aid in ids]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    if errors:
        raise errors[0]
    return stats
