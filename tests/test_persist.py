"""Write, close, reopen: everything is still there."""

from __future__ import annotations

from cairn.agents import run_workers
from cairn.graph import Graph
from cairn.scenario import seed
from cairn.tasks import claim_task

COUNTS = "MATCH (n) RETURN labels(n)[0] AS type, count(*) AS n ORDER BY type"
EDGES = "MATCH ()-[r]->() RETURN type(r) AS type, count(*) AS n ORDER BY type"


def test_demo_survives_close_and_reopen(tmp_path) -> None:
    store = tmp_path / "store"
    with Graph(store) as g:
        seed(g)
        run_workers(g, work_s=0)
        nodes, edges = g.run(COUNTS), g.run(EDGES)
        vec = g.run("MATCH (d:Decision {id: 'D-1'}) RETURN size(d.emb) AS n")

    assert vec == [{"n": 64}]
    assert {r["type"]: r["n"] for r in nodes}["Task"] == 8

    with Graph(store) as g:  # reopen: same counts, vector index and constraints still work
        assert g.run(COUNTS) == nodes
        assert g.run(EDGES) == edges
        assert g.run("MATCH (t:Task) WHERE t.status = 'done' RETURN count(t) AS n") == [{"n": 8}]
        sim = g.run("MATCH (d:Decision) SEARCH d IN (VECTOR INDEX dec_emb FOR $q LIMIT 1) SCORE AS s "
                    "RETURN d.id AS id, s", {"q": g.run("MATCH (d:Decision {id: 'D-1'}) RETURN d.emb AS e")[0]["e"]})
        assert sim[0]["id"] == "D-1" and sim[0]["s"] > 0.99


def test_claim_state_persists(tmp_path) -> None:
    store = tmp_path / "store"
    with Graph(store) as g:
        g.run("CREATE (:Agent {id: 'A', name: 'a'}), (:Task {id: 'T', title: 't', status: 'todo', version: 0})")
        assert claim_task(g, "A", "T")["status"] == "claimed"
    with Graph(store) as g:
        assert claim_task(g, "A", "T")["held_by"] == "A"
        assert g.run("MATCH (t:Task) RETURN t.status AS s, t.version AS v") == [{"s": "claimed", "v": 1}]
