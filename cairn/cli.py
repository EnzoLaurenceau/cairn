"""`python -m cairn demo | export`."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path
from typing import Any

from cairn.agents import Stats, run_workers
from cairn.graph import DEFAULT_STORE, Graph
from cairn.scenario import GOAL, RUN_ID, seed

DEFAULT_SNAPSHOT = Path(__file__).resolve().parent.parent / "web" / "snapshot.json"


def _report(g: Graph, s: Stats) -> str:
    names = {r["id"]: r["name"] for r in g.run("MATCH (a:Agent) RETURN a.id AS id, a.name AS name")}
    counts = g.run("MATCH (n) RETURN labels(n)[0] AS type, count(*) AS n ORDER BY type")
    done = g.run("MATCH (t:Task) WHERE t.status = 'done' RETURN count(t) AS n")[0]["n"]
    total = g.run("MATCH (t:Task) RETURN count(t) AS n")[0]["n"]
    dups = g.run("MATCH (t:Task)<-[c:CLAIMED]-() WITH t, count(c) AS n WHERE n > 1 RETURN count(t) AS n")[0]["n"]
    lines = [f'Cairn demo: run {RUN_ID} "{GOAL}"',
             f"tasks done: {done}/{total}, double claims: {dups}",
             f"winners: {sum(s.won.values())} claims = " + ", ".join(
                 f"{names[a]} {n}" for a, n in sorted(s.won.items())),
             f"conflicts: {sum(s.conflicts.values())} ({', '.join(f'{k} {v}' for k, v in sorted(s.conflicts.items())) or 'none'})",
             f"decisions recorded by workers: {s.decisions}"]
    for c in s.contradictions:
        lines.append(f"  flagged: {c['decision']} ({names[c['by']]}, {c['task']}) contradicts {c['id']} "
                     f"(cosine {c['score']})")
    lines.append("graph: " + ", ".join(f"{r['type']} {r['n']}" for r in counts))
    return "\n".join(lines)


def cmd_demo(args: argparse.Namespace) -> int:
    store = Path(args.store)
    if store.exists() and any(store.iterdir()):
        if store.resolve() != DEFAULT_STORE.resolve() and not args.fresh:
            print(f"error: {store} is not empty. Pass --fresh to wipe it.", file=sys.stderr)
            return 2
        shutil.rmtree(store)
    with Graph(store) as g:
        seed(g)
        stats = run_workers(g, work_s=args.work_ms / 1000)
        print(_report(g, stats))
    return 0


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


def cmd_export(args: argparse.Namespace) -> int:
    with Graph(args.store) as g:
        snap = export_snapshot(g)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(snap, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {out}: {len(snap['nodes'])} nodes, {len(snap['edges'])} edges")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="cairn")
    sub = p.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("demo", help="seed the scenario and let 4 scripted workers race for the tasks")
    d.add_argument("--store", default=str(DEFAULT_STORE))
    d.add_argument("--fresh", action="store_true", help="wipe a non-default store first")
    d.add_argument("--work-ms", type=float, default=5.0, help="simulated work time per task")
    d.set_defaults(fn=cmd_demo)
    e = sub.add_parser("export", help="write a JSON snapshot of the store for the web viewer")
    e.add_argument("--store", default=str(DEFAULT_STORE))
    e.add_argument("--out", default=str(DEFAULT_SNAPSHOT))
    e.set_defaults(fn=cmd_export)
    args = p.parse_args(argv)
    return args.fn(args)
