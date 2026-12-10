"""`cairn history` builds the real story of the repo, and `why` answers on it."""

from cairn.graph import Graph
from cairn.history import DECISIONS, build
from cairn.queries import why


def test_history_graph_answers_why(tmp_path) -> None:
    with Graph(tmp_path / "history") as g:
        counts = build(g)
        assert counts["Decision"] == len(DECISIONS)  # every SPIKE.md marker was found, or build() raised
        w = why(g, "cairn/server.py")
    assert w["decisions"], "server.py lost its decisions"
    assert all(any(e["uri"].startswith("SPIKE.md#L") for e in d["evidence"]) for d in w["decisions"])
    assert w["edits"] and w["edits"][0]["name"] == "BUILD-1 session"
