"""Context for an agent: graph traversal + vector search, with provenance.

`get_context` walks 2-3 hops around a task (dependencies, active decisions,
evidence, files) and ranks the decisions/evidence found there by vector
similarity to the task. Every item carries the path it was reached by, so an
agent can answer "why am I being told this?".
`record_decision` writes a decision and flags it when it contradicts an
active decision in the same neighbourhood.
"""

from __future__ import annotations

from typing import Any

from cairn.embed import embed
from cairn.graph import Graph, Run

CONTRADICTION_THRESHOLD = 0.9
_SIMILAR = 5  # how many near-duplicates to consider when recording a decision


def _chain(*parts: str) -> str:
    return " ".join(parts)


def get_context(g: Graph, task_id: str, top_k: int = 5) -> dict[str, Any]:
    return g.atomic(lambda run: _get_context(run, task_id, top_k))


def _get_context(run: Run, task_id: str, top_k: int) -> dict[str, Any]:
    task = run("MATCH (t:Task {id: $tid}) RETURN properties(t) AS p", {"tid": task_id})
    if not task:
        return {"error": "unknown_task", "task": task_id}
    task = task[0]["p"]

    # 1. Dependencies, up to 3 hops. `via` is the path of task ids; keep the shortest.
    deps: dict[str, dict[str, Any]] = {}
    via: dict[str, list[str]] = {task_id: [task_id]}  # task id -> shortest id path from the task
    for r in run("MATCH p = (t:Task {id: $tid})-[:DEPENDS_ON*1..3]->(d:Task) "
                 "RETURN d.id AS id, d.title AS title, d.status AS status, length(p) AS hops, "
                 "[n IN nodes(p) | n.id] AS via ORDER BY hops, id", {"tid": task_id}):
        if r["id"] in deps:
            continue
        via[r["id"]] = r["via"]
        deps[r["id"]] = {"id": r["id"], "title": r["title"], "status": r["status"],
                         "hops": r["hops"], "provenance": _dep_path(r["via"])}
    ids = list(via)

    # 2. Active decisions about those tasks (2 hops) or about the files they touch (3 hops).
    decisions: dict[str, dict[str, Any]] = {}
    for r in run("MATCH (n:Task) WHERE n.id IN $ids "
                 "MATCH (d:Decision)-[:ABOUT]->(n) WHERE d.status = 'active' "
                 "OPTIONAL MATCH (a:Agent)-[:MADE]->(d) "
                 "RETURN d.id AS id, d.summary AS summary, d.rationale AS rationale, "
                 "n.id AS at, a.id AS by, a.name AS by_name ORDER BY id", {"ids": ids}):
        decisions.setdefault(r["id"], _decision(r, _chain(_dep_path(via[r["at"]]), f"<-ABOUT- {r['id']}")))
    for r in run("MATCH (n:Task) WHERE n.id IN $ids "
                 "MATCH (n)-[:TOUCHES]->(f:Artifact)<-[:ABOUT]-(d:Decision) WHERE d.status = 'active' "
                 "OPTIONAL MATCH (a:Agent)-[:MADE]->(d) "
                 "RETURN d.id AS id, d.summary AS summary, d.rationale AS rationale, "
                 "n.id AS at, f.path AS file, a.id AS by, a.name AS by_name ORDER BY id", {"ids": ids}):
        decisions.setdefault(r["id"], _decision(
            r, _chain(_dep_path(via[r["at"]]), f"-TOUCHES-> {r['file']} <-ABOUT- {r['id']}")))

    # 3. Evidence on those decisions (3 hops from the task).
    evidence: dict[str, dict[str, Any]] = {}
    if decisions:
        for r in run("MATCH (e:Evidence)-[r:SUPPORTS|REFUTES]->(d:Decision) WHERE d.id IN $dids "
                     "RETURN e.id AS id, e.kind AS kind, e.uri AS uri, e.excerpt AS excerpt, "
                     "type(r) AS rel, d.id AS decision ORDER BY id", {"dids": list(decisions)}):
            evidence.setdefault(r["id"], {
                "id": r["id"], "kind": r["kind"], "uri": r["uri"], "excerpt": r["excerpt"],
                "relation": r["rel"], "decision": r["decision"],
                "provenance": _chain(decisions[r["decision"]]["provenance"], f"<-{r['rel']}- {r['id']}")})

    # 4. Files the neighbourhood touches, and who edited them last.
    files: dict[str, dict[str, Any]] = {}
    for r in run("MATCH (n:Task) WHERE n.id IN $ids MATCH (n)-[:TOUCHES]->(f:Artifact) "
                 "OPTIONAL MATCH (a:Agent)-[e:EDITED]->(f) "
                 "RETURN f.path AS path, n.id AS task, a.id AS by, e.rev AS rev ORDER BY path, rev", {"ids": ids}):
        f = files.setdefault(r["path"], {"path": r["path"], "touched_by": r["task"], "last_edit": None,
                                         "provenance": _chain(_dep_path(via[r["task"]]), f"-TOUCHES-> {r['path']}")})
        if r["by"] is not None:
            f["last_edit"] = {"agent": r["by"], "rev": r["rev"]}

    # 5. Contradictions among the decisions found.
    conflicts = []
    if decisions:
        conflicts = [{"decision": r["x"], "contradicts": r["y"], "score": round(r["score"], 3)}
                     for r in run("MATCH (x:Decision)-[c:CONTRADICTS]->(y:Decision) "
                                  "WHERE x.status = 'active' AND y.status = 'active' "
                                  "AND (x.id IN $dids OR y.id IN $dids) "
                                  "RETURN x.id AS x, y.id AS y, c.score AS score ORDER BY x, y",
                                  {"dids": list(decisions)})]

    # 6. Vector top-K among the neighbouring decisions and evidence. The WHERE after SCORE is a
    # pre-filter in Relate (SPIKE.md), so LIMIT counts neighbours only.
    q = embed(f"{task['title']} {task.get('description', '')}")
    ranked: list[dict[str, Any]] = []
    if decisions:
        for r in run(f"MATCH (d:Decision) SEARCH d IN (VECTOR INDEX dec_emb FOR $q LIMIT {int(top_k)}) "
                     "SCORE AS sim WHERE d.id IN $ids RETURN d.id AS id, sim", {"q": q, "ids": list(decisions)}):
            d = decisions[r["id"]]
            ranked.append({"kind": "decision", "id": d["id"], "text": d["summary"],
                           "similarity": round(r["sim"], 3), "provenance": d["provenance"]})
    if evidence:
        for r in run(f"MATCH (e:Evidence) SEARCH e IN (VECTOR INDEX ev_emb FOR $q LIMIT {int(top_k)}) "
                     "SCORE AS sim WHERE e.id IN $ids RETURN e.id AS id, sim", {"q": q, "ids": list(evidence)}):
            e = evidence[r["id"]]
            ranked.append({"kind": "evidence", "id": e["id"], "text": e["excerpt"],
                           "similarity": round(r["sim"], 3), "provenance": e["provenance"]})
    ranked.sort(key=lambda x: (-x["similarity"], x["id"]))

    return {
        "task": task,
        "dependencies": sorted(deps.values(), key=lambda d: (d["hops"], d["id"])),
        "decisions": list(decisions.values()),
        "evidence": list(evidence.values()),
        "artifacts": list(files.values()),
        "conflicts": conflicts,
        "top_k": ranked[:top_k],
    }


def _dep_path(ids: list[str]) -> str:
    return " -DEPENDS_ON-> ".join(ids)


def _decision(r: dict[str, Any], provenance: str) -> dict[str, Any]:
    return {"id": r["id"], "summary": r["summary"], "rationale": r["rationale"],
            "by": r["by"], "by_name": r["by_name"], "about": r["at"], "provenance": provenance}


def record_decision(g: Graph, agent_id: str, task_id: str, summary: str, rationale: str = "",
                    artifact: str | None = None, supersedes: str | None = None) -> dict[str, Any]:
    """Record a decision. Flags CONTRADICTS (cosine > 0.9) against active decisions nearby."""
    return g.atomic(lambda run: _record_decision(run, agent_id, task_id, summary, rationale, artifact, supersedes))


def _record_decision(run: Run, agent_id: str, task_id: str, summary: str, rationale: str,
                     artifact: str | None, supersedes: str | None) -> dict[str, Any]:
    if not run("MATCH (a:Agent {id: $a}), (t:Task {id: $t}) RETURN t.id AS id", {"a": agent_id, "t": task_id}):
        return {"status": "error", "reason": "unknown_agent_or_task"}
    emb = embed(summary)

    # Neighbourhood = tasks within 3 DEPENDS_ON hops (either direction) and the files they touch.
    near = [r["id"] for r in run("MATCH (:Task {id: $t})-[:DEPENDS_ON*0..3]-(n:Task) RETURN DISTINCT n.id AS id",
                                 {"t": task_id})]
    cands = {r["id"] for r in run(
        "MATCH (n:Task) WHERE n.id IN $near MATCH (d:Decision)-[:ABOUT]->(n) WHERE d.status = 'active' "
        "RETURN d.id AS id UNION "
        "MATCH (n:Task) WHERE n.id IN $near MATCH (n)-[:TOUCHES]->(:Artifact)<-[:ABOUT]-(d:Decision) "
        "WHERE d.status = 'active' RETURN d.id AS id", {"near": near})}
    cands.discard(supersedes or "")
    clashes = []
    if cands:  # search BEFORE writing: the new decision must not match itself
        clashes = run(f"MATCH (d:Decision) SEARCH d IN (VECTOR INDEX dec_emb FOR $q LIMIT {_SIMILAR}) "
                      "SCORE AS sim WHERE d.id IN $ids AND sim > $th "
                      "OPTIONAL MATCH (a:Agent)-[:MADE]->(d) "
                      "RETURN d.id AS id, d.summary AS summary, a.id AS by, sim ORDER BY sim DESC",
                      {"q": emb, "ids": list(cands), "th": CONTRADICTION_THRESHOLD})

    did = f"D-{run('MATCH (d:Decision) RETURN count(d) AS n')[0]['n'] + 1}"
    run("MATCH (a:Agent {id: $a}), (t:Task {id: $t}) "
        "CREATE (d:Decision {id: $id, summary: $s, rationale: $r, ts: datetime(), status: 'active', emb: $e}) "
        "CREATE (a)-[:MADE]->(d) CREATE (d)-[:ABOUT]->(t)",
        {"a": agent_id, "t": task_id, "id": did, "s": summary, "r": rationale, "e": emb})
    if artifact:
        run("MATCH (d:Decision {id: $id}) MERGE (f:Artifact {path: $p}) CREATE (d)-[:ABOUT]->(f)",
            {"id": did, "p": artifact})
    if supersedes:
        run("MATCH (new:Decision {id: $new}), (old:Decision {id: $old}) "
            "SET old.status = 'superseded' CREATE (new)-[:SUPERSEDES]->(old)", {"new": did, "old": supersedes})
    for c in clashes:
        run("MATCH (new:Decision {id: $new}), (old:Decision {id: $old}) "
            "CREATE (new)-[:CONTRADICTS {score: $s}]->(old)", {"new": did, "old": c["id"], "s": c["sim"]})
    return {"status": "recorded", "decision": did, "superseded": supersedes,
            "contradicts": [{"id": c["id"], "summary": c["summary"], "by": c["by"], "score": round(c["sim"], 3)}
                            for c in clashes]}


def attach_evidence(g: Graph, decision_id: str, kind: str, uri: str, excerpt: str,
                    supports: bool = True) -> dict[str, Any]:
    """Attach evidence (test | log | url | diff) that SUPPORTS or REFUTES a decision."""
    rel = "SUPPORTS" if supports else "REFUTES"

    def work(run: Run) -> dict[str, Any]:
        if not run("MATCH (d:Decision {id: $id}) RETURN d.id AS id", {"id": decision_id}):
            return {"status": "error", "reason": "unknown_decision"}
        eid = f"E-{run('MATCH (e:Evidence) RETURN count(e) AS n')[0]['n'] + 1}"
        run(f"MATCH (d:Decision {{id: $d}}) CREATE (e:Evidence {{id: $id, kind: $k, uri: $u, excerpt: $x, "
            f"emb: $e}})-[:{rel}]->(d)",
            {"d": decision_id, "id": eid, "k": kind, "u": uri, "x": excerpt, "e": embed(excerpt)})
        return {"status": "attached", "evidence": eid, "relation": rel, "decision": decision_id}

    return g.atomic(work)
