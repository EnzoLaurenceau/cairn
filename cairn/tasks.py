"""Task lifecycle: atomic claim, release, complete.

A claim is ONE Cypher statement: the status check and the write cannot be split,
so when N agents race for a task, exactly one statement returns a row. The
others get zero rows and are told who holds the task (`conflict`).
"""

from __future__ import annotations

from typing import Any

from cairn.graph import Graph, Run

# Status check, unmet dependencies, and artifact collision (another agent already
# holds a task that TOUCHES the same file) are all conditions of the same statement.
_CLAIM = """
MATCH (t:Task {id: $tid}) WHERE t.status = 'todo'
  AND NOT EXISTS { (t)-[:DEPENDS_ON]->(d:Task) WHERE d.status <> 'done' }
  AND NOT EXISTS { (t)-[:TOUCHES]->(:Artifact)<-[:TOUCHES]-(o:Task)<-[:CLAIMED]-(x:Agent)
                   WHERE o.status = 'claimed' AND x.id <> $aid }
MATCH (a:Agent {id: $aid})
SET t.status = 'claimed', t.version = t.version + 1
CREATE (a)-[:CLAIMED {at: datetime()}]->(t)
RETURN t.id AS id, t.version AS version
"""


def ensure_agent(g: Graph, agent_id: str, name: str, kind: str = "worker") -> None:
    g.run("MERGE (a:Agent {id: $id}) SET a.name = $name, a.kind = $kind",
          {"id": agent_id, "name": name, "kind": kind})


def claim_task(g: Graph, agent_id: str, task_id: str) -> dict[str, Any]:
    """Try to claim a task. Returns {"status": "claimed", ...} or {"status": "conflict"|..., ...}."""

    def work(run: Run) -> dict[str, Any]:
        rows = run(_CLAIM, {"tid": task_id, "aid": agent_id})
        if rows:
            return {"status": "claimed", "task": task_id, "agent": agent_id,
                    "version": rows[0]["version"]}
        return _explain_failure(run, agent_id, task_id)

    return g.atomic(work)


def _explain_failure(run: Run, agent_id: str, task_id: str) -> dict[str, Any]:
    """The claim returned no row: say why, and name the agent in the way."""
    base = {"task": task_id, "agent": agent_id}
    if not run("MATCH (a:Agent {id: $aid}) RETURN a.id AS id", {"aid": agent_id}):
        return {**base, "status": "error", "reason": "unknown_agent", "retryable": False}
    task = run("MATCH (t:Task {id: $tid}) RETURN t.status AS status", {"tid": task_id})
    if not task:
        return {**base, "status": "error", "reason": "unknown_task", "retryable": False}
    status = task[0]["status"]
    if status == "done":
        return {**base, "status": "conflict", "reason": "done", "retryable": False}
    if status == "claimed":
        holder = run("MATCH (a:Agent)-[:CLAIMED]->(t:Task {id: $tid}) WHERE t.status = 'claimed' "
                     "RETURN a.id AS id, a.name AS name", {"tid": task_id})
        h = holder[0] if holder else {}
        return {**base, "status": "conflict", "reason": "taken", "retryable": True,
                "held_by": h.get("id"), "held_by_name": h.get("name")}
    blockers = run("MATCH (:Task {id: $tid})-[:DEPENDS_ON]->(d:Task) WHERE d.status <> 'done' "
                   "RETURN d.id AS id ORDER BY id", {"tid": task_id})
    if blockers:
        return {**base, "status": "blocked", "reason": "dependencies", "retryable": True,
                "blocked_by": [b["id"] for b in blockers]}
    clash = run("MATCH (:Task {id: $tid})-[:TOUCHES]->(f:Artifact)<-[:TOUCHES]-(o:Task)<-[:CLAIMED]-(x:Agent) "
                "WHERE o.status = 'claimed' AND x.id <> $aid "
                "RETURN f.path AS path, o.id AS task, x.id AS id, x.name AS name ORDER BY path", {"tid": task_id, "aid": agent_id})
    if clash:
        c = clash[0]
        return {**base, "status": "conflict", "reason": "artifact_collision", "retryable": True,
                "held_by": c["id"], "held_by_name": c["name"], "artifact": c["path"], "other_task": c["task"]}
    # ponytail: lost a race between the claim and this diagnosis; the caller just retries
    return {**base, "status": "conflict", "reason": "retry", "retryable": True}


def _finish(g: Graph, agent_id: str, task_id: str, new_status: str, drop_claim: bool) -> dict[str, Any]:
    """Only the holder can release or complete its task."""
    drop = "DELETE c" if drop_claim else ""
    extra = ", t.completed_at = datetime()" if new_status == "done" else ""
    rows = g.run(
        "MATCH (a:Agent {id: $aid})-[c:CLAIMED]->(t:Task {id: $tid}) WHERE t.status = 'claimed' "
        f"SET t.status = $st, t.version = t.version + 1{extra} {drop} RETURN t.id AS id",
        {"aid": agent_id, "tid": task_id, "st": new_status})
    if rows:
        return {"status": new_status, "task": task_id, "agent": agent_id}
    return {"status": "error", "reason": "not_holder", "task": task_id, "agent": agent_id, "retryable": False}


def release_task(g: Graph, agent_id: str, task_id: str) -> dict[str, Any]:
    return _finish(g, agent_id, task_id, "todo", drop_claim=True)


def complete_task(g: Graph, agent_id: str, task_id: str) -> dict[str, Any]:
    return _finish(g, agent_id, task_id, "done", drop_claim=False)


def record_edit(g: Graph, agent_id: str, path: str) -> int:
    """Agent edited a file: add an EDITED edge with a growing revision number."""

    def work(run: Run) -> int:
        rev = run("MATCH ()-[e:EDITED]->(f:Artifact {path: $p}) RETURN count(e) AS n", {"p": path})[0]["n"] + 1
        run("MATCH (a:Agent {id: $aid}) MERGE (f:Artifact {path: $p}) "
            "CREATE (a)-[:EDITED {rev: $rev, at: datetime()}]->(f)", {"aid": agent_id, "p": path, "rev": rev})
        return rev

    return g.atomic(work)
