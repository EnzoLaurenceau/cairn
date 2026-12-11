"""Read-only questions agents ask: `why` a file looks the way it does, `whats_blocking` a task."""

from __future__ import annotations

from typing import Any

from cairn.graph import Graph, Run

# Everything that stands on a premise: the decisions it justifies, and the decisions resting on those.
_FALLS = ("MATCH path = (:Premise {id: $p})-[:JUSTIFIES]->(:Decision)<-[:RESTS_ON*0..6]-(d:Decision) ")


def what_if(g: Graph, premise_id: str) -> dict[str, Any]:
    """If this premise stopped being true: what falls, wave by wave, down to files, tests and agent work."""
    return g.atomic(lambda run: _what_if(run, premise_id))


def _what_if(run: Run, pid: str) -> dict[str, Any]:
    p = run("MATCH (p:Premise {id: $p}) RETURN p.statement AS statement, p.status AS status, "
            "p.observed AS observed, p.source AS source", {"p": pid})
    if not p:
        return {"error": "unknown_premise", "premise": pid,
                "known": [r["id"] for r in run("MATCH (p:Premise) RETURN p.id AS id ORDER BY id")]}
    decisions = run(_FALLS + "RETURN d.id AS id, d.summary AS summary, min(length(path)) AS wave ORDER BY wave, id",
                    {"p": pid})
    files = [r["path"] for r in run(_FALLS + "MATCH (d)-[:ABOUT]->(f:Artifact) RETURN DISTINCT f.path AS path "
                                    "ORDER BY path", {"p": pid})]
    tests = [r["uri"] for r in run(_FALLS + "MATCH (e:Evidence {kind: 'test'})-[:SUPPORTS]->(d) "
                                   "RETURN DISTINCT e.uri AS uri ORDER BY uri", {"p": pid})]
    # ponytail: work at risk = a session's cost split evenly over the files it wrote; per-file token counts would be finer
    work = run("MATCH (s:Agent {measured: true})-[:EDITED]->(f:Artifact) WHERE f.path IN $files "
               "WITH s, count(DISTINCT f) AS hit "
               "MATCH (s)-[:EDITED]->(w:Artifact) WITH s, hit, count(DISTINCT w) AS written "
               "RETURN s.name AS session, hit AS files_hit, written AS files_written, "
               "s.api_eur * hit / written AS eur_at_risk, s.wall_s * hit / written AS seconds_at_risk "
               "ORDER BY eur_at_risk DESC", {"files": files})
    # files that carry an amount (the quotes scenario): what a customer was promised on this fact
    quotes = run(_FALLS + "MATCH (d)-[:ABOUT]->(f:Artifact) WHERE f.amount_eur IS NOT NULL "
                 "RETURN DISTINCT f.path AS path, f.amount_eur AS eur ORDER BY path", {"p": pid})
    return {"premise": pid, **p[0], "decisions": decisions, "files": files, "tests_to_rerun": tests,
            "quotes": quotes, "quotes_eur": sum(q["eur"] for q in quotes),
            "work_at_risk": work, "eur_at_risk": round(sum(w["eur_at_risk"] for w in work), 2),
            "minutes_at_risk": round(sum(w["seconds_at_risk"] for w in work) / 60, 1)}


def why(g: Graph, artifact_path: str) -> dict[str, Any]:
    """Decisions about a file (directly, or through a task that touches it), their proof and last editors."""
    return g.atomic(lambda run: _why(run, artifact_path))


def _why(run: Run, path: str) -> dict[str, Any]:
    if not run("MATCH (f:Artifact {path: $p}) RETURN f.path AS p", {"p": path}):
        return {"error": "unknown_artifact", "artifact": path,
                "hint": "paths are relative to the project root, e.g. config/limits.yaml"}
    decisions = run(
        "MATCH (d:Decision)-[:ABOUT]->(f:Artifact {path: $p}) "
        "OPTIONAL MATCH (a:Agent)-[:MADE]->(d) OPTIONAL MATCH (d)-[:ABOUT]->(t:Task) "
        "OPTIONAL MATCH (d)-[:SUPERSEDES]->(old:Decision) OPTIONAL MATCH (d)-[c:CONTRADICTS]->(rival:Decision) "
        "RETURN d.id AS id, d.summary AS summary, d.rationale AS rationale, d.status AS status, "
        "a.id AS by, a.name AS by_name, t.id AS task, old.id AS supersedes, "
        "rival.id AS contradicts, c.score AS score ORDER BY id", {"p": path})
    by_id: dict[str, dict[str, Any]] = {}
    for r in decisions:
        d = by_id.setdefault(r["id"], {
            "id": r["id"], "summary": r["summary"], "rationale": r["rationale"], "status": r["status"],
            "by": r["by"], "by_name": r["by_name"], "task": r["task"], "supersedes": r["supersedes"],
            "contradicts": [], "evidence": []})
        if r["contradicts"] and r["contradicts"] not in d["contradicts"]:
            d["contradicts"].append(r["contradicts"])
    if by_id:
        for r in run("MATCH (e:Evidence)-[rel:SUPPORTS|REFUTES]->(d:Decision) WHERE d.id IN $ids "
                     "RETURN d.id AS d, e.id AS id, e.kind AS kind, e.uri AS uri, e.excerpt AS excerpt, "
                     "type(rel) AS relation ORDER BY id", {"ids": list(by_id)}):
            by_id[r["d"]]["evidence"].append({k: r[k] for k in ("id", "kind", "uri", "excerpt", "relation")})
    edits = run("MATCH (a:Agent)-[e:EDITED]->(:Artifact {path: $p}) "
                "RETURN a.id AS agent, a.name AS name, e.rev AS rev ORDER BY rev", {"p": path})
    tasks = run("MATCH (t:Task)-[:TOUCHES]->(:Artifact {path: $p}) "
                "RETURN t.id AS id, t.title AS title, t.status AS status ORDER BY id", {"p": path})
    return {"artifact": path, "decisions": list(by_id.values()), "edits": edits, "tasks": tasks}


def whats_blocking(g: Graph, task_id: str) -> dict[str, Any]:
    """Why a task cannot be claimed right now: open dependencies (any depth) and files held by others."""
    return g.atomic(lambda run: _blocking(run, task_id))


def _blocking(run: Run, tid: str) -> dict[str, Any]:
    t = run("MATCH (t:Task {id: $t}) RETURN t.status AS status, t.title AS title", {"t": tid})
    if not t:
        return {"error": "unknown_task", "task": tid}
    deps = run("MATCH p = (:Task {id: $t})-[:DEPENDS_ON*1..5]->(d:Task) WHERE d.status <> 'done' "
               "OPTIONAL MATCH (a:Agent)-[:CLAIMED]->(d) WHERE d.status = 'claimed' "
               "RETURN d.id AS id, d.title AS title, d.status AS status, min(length(p)) AS hops, "
               "a.id AS held_by, a.name AS held_by_name ORDER BY hops, id", {"t": tid})
    files = run("MATCH (:Task {id: $t})-[:TOUCHES]->(f:Artifact)<-[:TOUCHES]-(o:Task)<-[:CLAIMED]-(x:Agent) "
                "WHERE o.status = 'claimed' AND o.id <> $t "
                "RETURN f.path AS path, o.id AS task, x.id AS held_by, x.name AS held_by_name ORDER BY path",
                {"t": tid})
    status = t[0]["status"]
    # a task that is not 'todo' is not blocked, it is simply not available
    claimable = status == "todo" and not any(d["hops"] == 1 for d in deps) and not files
    return {"task": tid, "title": t[0]["title"], "status": status, "claimable": claimable,
            "open_dependencies": deps, "file_collisions": files}
