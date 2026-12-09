"""The invariant that carries Cairn: N agents, one task, exactly one winner."""

from __future__ import annotations

import threading

import pytest

from cairn.graph import Graph
from cairn.tasks import claim_task, complete_task, ensure_agent, release_task

N_WORKERS = 6
ITERATIONS = 10_000


def _race(g: Graph, task_id: str, agents: list[str]) -> list[dict]:
    results: list[dict] = []
    lock = threading.Lock()
    barrier = threading.Barrier(len(agents))

    def go(aid: str) -> None:
        barrier.wait()  # release all threads at once
        res = claim_task(g, aid, task_id)
        with lock:
            results.append(res)

    threads = [threading.Thread(target=go, args=(a,)) for a in agents]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return results


@pytest.fixture
def graph():
    with Graph(":memory:") as g:
        agents = [f"A-{i}" for i in range(N_WORKERS)]
        for a in agents:
            ensure_agent(g, a, f"worker-{a}")
        g.agents = agents  # type: ignore[attr-defined]
        yield g


def test_one_winner_in_200_races(graph: Graph) -> None:
    for i in range(ITERATIONS):
        tid = f"T-{i}"
        graph.run("CREATE (:Task {id: $id, title: 'x', status: 'todo', version: 0})", {"id": tid})
        results = _race(graph, tid, graph.agents)

        winners = [r for r in results if r["status"] == "claimed"]
        losers = [r for r in results if r["status"] != "claimed"]
        assert len(winners) == 1, f"race {i}: {len(winners)} winners"
        assert len(losers) == N_WORKERS - 1
        for r in losers:  # every loser is told who holds the task, and may retry elsewhere
            assert r["status"] == "conflict" and r["reason"] == "taken" and r["retryable"]
            assert r["held_by"] == winners[0]["agent"]

        edges = graph.run("MATCH (a:Agent)-[:CLAIMED]->(t:Task {id: $id}) RETURN a.id AS a", {"id": tid})
        task = graph.run("MATCH (t:Task {id: $id}) RETURN t.status AS s, t.version AS v", {"id": tid})[0]
        assert [e["a"] for e in edges] == [winners[0]["agent"]]  # 0 double claim
        assert task == {"s": "claimed", "v": 1}


def test_dependencies_block_a_claim(graph: Graph) -> None:
    graph.run("CREATE (b:Task {id: 'B', title: 'b', status: 'todo', version: 0}), "
              "(a:Task {id: 'A', title: 'a', status: 'todo', version: 0}), (a)-[:DEPENDS_ON]->(b)")
    res = claim_task(graph, "A-0", "A")
    assert res["status"] == "blocked" and res["blocked_by"] == ["B"]
    assert claim_task(graph, "A-0", "B")["status"] == "claimed"
    assert claim_task(graph, "A-1", "A")["status"] == "blocked"  # B is claimed, not done
    assert complete_task(graph, "A-0", "B")["status"] == "done"
    assert claim_task(graph, "A-1", "A")["status"] == "claimed"


def test_artifact_collision_names_the_agent_at_work(graph: Graph) -> None:
    graph.run("CREATE (f:Artifact {path: 'src/x.py'}), "
              "(a:Task {id: 'A', title: 'a', status: 'todo', version: 0})-[:TOUCHES]->(f), "
              "(b:Task {id: 'B', title: 'b', status: 'todo', version: 0})-[:TOUCHES]->(f)")
    assert claim_task(graph, "A-0", "A")["status"] == "claimed"
    res = claim_task(graph, "A-1", "B")
    assert (res["status"], res["reason"], res["held_by"], res["artifact"], res["other_task"]) == (
        "conflict", "artifact_collision", "A-0", "src/x.py", "A")
    assert claim_task(graph, "A-0", "B")["status"] == "claimed"  # same agent: no collision with itself
    assert release_task(graph, "A-0", "A")["status"] == "todo"
    assert claim_task(graph, "A-1", "A")["status"] == "conflict"  # A-0 still holds B, which touches x.py


def test_only_the_holder_can_release_or_complete(graph: Graph) -> None:
    graph.run("CREATE (:Task {id: 'A', title: 'a', status: 'todo', version: 0})")
    claim_task(graph, "A-0", "A")
    assert release_task(graph, "A-1", "A")["reason"] == "not_holder"
    assert complete_task(graph, "A-1", "A")["reason"] == "not_holder"
    assert release_task(graph, "A-0", "A")["status"] == "todo"
    assert claim_task(graph, "A-1", "A")["status"] == "claimed"  # back in the pool


def test_unknown_agent_or_task(graph: Graph) -> None:
    graph.run("CREATE (:Task {id: 'A', title: 'a', status: 'todo', version: 0})")
    assert claim_task(graph, "nobody", "A")["reason"] == "unknown_agent"
    assert claim_task(graph, "A-0", "nope")["reason"] == "unknown_task"


def test_race_on_a_directory_store(tmp_path) -> None:
    """Same invariant on the real, persistent store type (fewer rounds: disk is slower)."""
    with Graph(tmp_path / "store") as g:
        agents = [f"A-{i}" for i in range(N_WORKERS)]
        for a in agents:
            ensure_agent(g, a, a)
        for i in range(20):
            g.run("CREATE (:Task {id: $id, title: 'x', status: 'todo', version: 0})", {"id": f"T-{i}"})
            wins = [r for r in _race(g, f"T-{i}", agents) if r["status"] == "claimed"]
            assert len(wins) == 1
