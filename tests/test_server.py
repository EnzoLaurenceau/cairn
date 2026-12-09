"""HTTP surface of the daemon, through FastAPI's TestClient (same code path as uvicorn)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from cairn.graph import Graph
from cairn.scenario import seed
from cairn.server import create_app


@pytest.fixture()
def client(tmp_path):
    with Graph(tmp_path / "store") as g:
        seed(g)
        with TestClient(create_app(g)) as c:
            yield c


def call(c: TestClient, tool: str, **args):
    return c.post(f"/tools/{tool}", json=args)


def test_second_claim_is_a_conflict_that_names_the_winner(client) -> None:
    first = call(client, "claim_task", agent_id="A-2", task_id="T-1")
    assert first.status_code == 200 and first.json()["status"] == "claimed"
    second = call(client, "claim_task", agent_id="A-3", task_id="T-1")
    body = second.json()
    assert second.status_code == 409
    assert body["reason"] == "taken" and body["retryable"] is True
    assert body["held_by"] == "A-2" and "A-2" in body["message"]
    # both outcomes are in the live feed, in order
    kinds = [(e["kind"], e["agent"]) for e in client.get("/graph").json()["events"]]
    assert kinds == [("claimed", "A-2"), ("conflict", "A-3")]


def test_unknown_agent_is_registered_on_first_claim(client) -> None:
    res = call(client, "claim_task", agent_id="claude-session-1", task_id="T-2")
    assert res.json()["status"] == "claimed"


def test_dependencies_block_and_whats_blocking_explains(client) -> None:
    res = call(client, "claim_task", agent_id="A-2", task_id="T-4")
    assert res.status_code == 409 and res.json()["blocked_by"] == ["T-1", "T-2", "T-3"]
    b = call(client, "whats_blocking", task_id="T-4").json()
    assert b["claimable"] is False
    assert [d["id"] for d in b["open_dependencies"]] == ["T-1", "T-2", "T-3"]


def test_get_context_returns_provenance(client) -> None:
    ctx = call(client, "get_context", task_id="T-7").json()
    assert ctx["task"]["id"] == "T-7"
    assert ctx["decisions"] and all(d["provenance"] for d in ctx["decisions"])
    assert any("-DEPENDS_ON->" in d["provenance"] or "ABOUT" in d["provenance"] for d in ctx["decisions"])
    listed = {x["id"] for x in ctx["decisions"] + ctx["evidence"]}
    assert ctx["top_k"] and all(item["id"] in listed and 0 < item["similarity"] <= 1 for item in ctx["top_k"])
    assert all(e["provenance"].startswith(e["decision"]) for e in ctx["evidence"])


def test_decision_defaults_to_the_task_the_agent_holds(client) -> None:
    call(client, "claim_task", agent_id="A-2", task_id="T-2")
    rec = call(client, "record_decision", agent_id="A-2", summary="Token bucket", rationale="bursts",
               artifact="docs/adr-rate-limit.md").json()
    assert rec["status"] == "recorded"
    ev = call(client, "attach_evidence", decision_id=rec["decision"], kind="test", uri="t.py", excerpt="ok").json()
    assert ev["status"] == "attached"
    why = call(client, "why", artifact_path="docs/adr-rate-limit.md").json()
    d = next(x for x in why["decisions"] if x["id"] == rec["decision"])
    assert d["task"] == "T-2" and d["evidence"][0]["id"] == ev["evidence"]


def test_decision_without_a_held_task_says_what_to_do(client) -> None:
    res = call(client, "record_decision", agent_id="A-2", summary="x")
    assert res.status_code == 400 and "task_id" in res.json()["message"]


def test_release_and_complete_only_for_the_holder(client) -> None:
    call(client, "claim_task", agent_id="A-2", task_id="T-1")
    assert call(client, "complete_task", agent_id="A-3", task_id="T-1").status_code == 400
    assert call(client, "release_task", agent_id="A-2", task_id="T-1").json()["status"] == "todo"
    assert call(client, "claim_task", agent_id="A-3", task_id="T-1").status_code == 200


def test_graph_has_nodes_and_edges_and_no_embeddings(client) -> None:
    g = client.get("/graph").json()
    assert {n["label"] for n in g["nodes"]} >= {"Task", "Agent", "Decision", "Evidence", "Artifact", "Run"}
    assert {e["type"] for e in g["edges"]} >= {"DEPENDS_ON", "ABOUT", "MADE", "SUPPORTS", "TOUCHES"}
    assert not any("emb" in n["props"] for n in g["nodes"])


def test_health_and_bad_calls(client) -> None:
    assert client.get("/health").json()["status"] == "ok"
    assert call(client, "nope").status_code == 404
    assert call(client, "claim_task", agent_id="A-2").status_code == 422  # task_id missing
    assert call(client, "get_context", task_id="T-99").status_code == 404
