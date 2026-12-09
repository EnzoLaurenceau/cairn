"""Graph -> JSON (nodes + edges) for the web viewer."""

from __future__ import annotations

from typing import Any

from cairn.graph import Graph


def export_snapshot(g: Graph) -> dict[str, Any]:
    """Nodes and edges as JSON for the web viewer. Embeddings are left out."""
    nodes = [{"id": r["key"], "label": r["label"],
              "props": {k: v for k, v in r["props"].items() if k != "emb"}}
             for r in g.run("MATCH (n) RETURN coalesce(n.id, n.path) AS key, labels(n)[0] AS label, "
                            "properties(n) AS props ORDER BY label, key")]
    edges = [{"source": r["s"], "target": r["t"], "type": r["type"],
              "props": r["props"]}
             for r in g.run("MATCH (a)-[r]->(b) RETURN coalesce(a.id, a.path) AS s, coalesce(b.id, b.path) AS t, "
                            "type(r) AS type, properties(r) AS props ORDER BY type, s, t")]
    return {"nodes": nodes, "edges": edges}
