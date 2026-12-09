"""get_context returns dependencies and provenance; record_decision flags contradictions."""

from __future__ import annotations

import json

import pytest

from cairn.context import attach_evidence, get_context, record_decision
from cairn.embed import embed
from cairn.graph import Graph
from cairn.scenario import seed


@pytest.fixture
def g():
    with Graph(":memory:") as graph:
        seed(graph)
        yield graph


def test_embed_is_deterministic_and_normalized() -> None:
    a = embed("Use a token bucket")
    assert a == embed("Use a token bucket") and len(a) == 64
    assert abs(sum(x * x for x in a) - 1) < 1e-9
    assert embed("") == [0.0] * 64


def test_context_has_dependencies_and_provenance(g: Graph) -> None:
    for tid, agent, summary in [("T-1", "A-2", "Allow 100 requests per minute per API key"),
                                ("T-2", "A-2", "Use a token bucket so clients can burst")]:
        record_decision(g, agent, tid, summary, "because")
    ctx = get_context(g, "T-4")
    json.dumps(ctx)  # must be plain JSON

    deps = {d["id"]: d for d in ctx["dependencies"]}
    assert set(deps) == {"T-1", "T-2", "T-3"}
    assert deps["T-1"]["hops"] == 1 and deps["T-1"]["provenance"] == "T-4 -DEPENDS_ON-> T-1"

    by_id = {d["id"]: d for d in ctx["decisions"]}
    assert by_id["D-1"]["provenance"] == "T-4 -DEPENDS_ON-> T-1 <-ABOUT- D-1"  # the seeded human decision
    ev = {e["id"]: e for e in ctx["evidence"]}
    assert ev["E-1"]["provenance"].endswith("<-ABOUT- D-1 <-SUPPORTS- E-1")
    assert {a["path"] for a in ctx["artifacts"]} >= {"config/limits.yaml", "src/limiter/core.py"}

    # every item, including the vector hits, says how it was reached
    for item in ctx["top_k"] + ctx["decisions"] + ctx["evidence"] + ctx["dependencies"] + ctx["artifacts"]:
        assert item["provenance"].startswith("T-4")
    assert ctx["top_k"] and all(0 <= i["similarity"] <= 1.0001 for i in ctx["top_k"])
    assert [i["similarity"] for i in ctx["top_k"]] == sorted((i["similarity"] for i in ctx["top_k"]), reverse=True)


def test_top_k_is_limited_to_the_neighbourhood(g: Graph) -> None:
    # T-8 is not a neighbour of T-1 (it depends on T-6/T-7, not the other way round)
    record_decision(g, "A-2", "T-8", "Document the limits with curl examples", "x")
    ctx = get_context(g, "T-1", top_k=10)
    assert "D-3" not in {i["id"] for i in ctx["top_k"]}


def test_unknown_task(g: Graph) -> None:
    assert get_context(g, "T-99")["error"] == "unknown_task"


def test_contradiction_is_flagged(g: Graph) -> None:
    first = record_decision(g, "A-2", "T-3", "Keep the rate limit counters per API key in Redis with a fixed window expiry")
    assert first["contradicts"] == []
    second = record_decision(g, "A-3", "T-4",
                             "Keep the rate limit counters per API key in process memory with a fixed window expiry")
    assert [c["id"] for c in second["contradicts"]] == [first["decision"]]
    assert second["contradicts"][0]["score"] > 0.9
    edge = g.run("MATCH (n:Decision {id: $n})-[c:CONTRADICTS]->(o:Decision {id: $o}) RETURN c.score AS s",
                 {"n": second["decision"], "o": first["decision"]})
    assert edge and edge[0]["s"] > 0.9
    assert get_context(g, "T-4")["conflicts"] == [
        {"decision": second["decision"], "contradicts": first["decision"], "score": edge[0]["s"] and round(edge[0]["s"], 3)}]


def test_unrelated_decision_is_not_flagged(g: Graph) -> None:
    record_decision(g, "A-2", "T-3", "Keep the rate limit counters per API key in Redis with a fixed window expiry")
    res = record_decision(g, "A-3", "T-4", "Mount the limiter as middleware before authentication")
    assert res["contradicts"] == []


def test_supersession_is_not_a_contradiction(g: Graph) -> None:
    old = record_decision(g, "A-2", "T-1", "Allow 100 requests per minute per API key")
    new = record_decision(g, "A-2", "T-1", "Allow 100 requests per minute per API key with a burst of 20",
                          supersedes=old["decision"])
    assert new["contradicts"] == []
    assert g.run("MATCH (d:Decision {id: $id}) RETURN d.status AS s", {"id": old["decision"]}) == [{"s": "superseded"}]
    assert g.run("MATCH (:Decision {id: $n})-[:SUPERSEDES]->(:Decision {id: $o}) RETURN count(*) AS n",
                 {"n": new["decision"], "o": old["decision"]}) == [{"n": 1}]
    ids = {d["id"] for d in get_context(g, "T-1")["decisions"]}
    assert old["decision"] not in ids and new["decision"] in ids


def test_evidence_refutes(g: Graph) -> None:
    res = attach_evidence(g, "D-1", "test", "tests/x.py", "two instances allow 200", supports=False)
    assert res["relation"] == "REFUTES"
    assert attach_evidence(g, "D-404", "test", "x", "y")["reason"] == "unknown_decision"
