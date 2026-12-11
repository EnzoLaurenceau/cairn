"""`python -m cairn demo | serve | export`."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import time
import sys
from pathlib import Path
from typing import Any

from cairn.agents import Stats, run_workers
from cairn.graph import DEFAULT_STORE, Graph
from cairn.scenario import seed
from cairn.snapshot import export_snapshot

DEFAULT_SNAPSHOT = Path(__file__).resolve().parent.parent / "web" / "snapshot.json"


def _report(g: Graph, s: Stats) -> str:
    names = {r["id"]: r["name"] for r in g.run("MATCH (a:Agent) RETURN a.id AS id, a.name AS name")}
    counts = g.run("MATCH (n) RETURN labels(n)[0] AS type, count(*) AS n ORDER BY type")
    done = g.run("MATCH (t:Task) WHERE t.status = 'done' RETURN count(t) AS n")[0]["n"]
    total = g.run("MATCH (t:Task) RETURN count(t) AS n")[0]["n"]
    dups = g.run("MATCH (t:Task)<-[c:CLAIMED]-() WITH t, count(c) AS n WHERE n > 1 RETURN count(t) AS n")[0]["n"]
    run = g.run("MATCH (r:Run) RETURN r.id AS id, r.goal AS goal LIMIT 1")[0]
    lines = [f'Cairn demo: run {run["id"]} "{run["goal"]}"',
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


def _fresh_store(args: argparse.Namespace) -> bool:
    """Empty the store before a demo. False (and a message) if it is a custom store and --fresh is missing."""
    store = Path(args.store)
    if store.exists() and any(store.iterdir()):
        if store.resolve() != DEFAULT_STORE.resolve() and not args.fresh:
            print(f"error: {store} is not empty. Pass --fresh to wipe it.", file=sys.stderr)
            return False
        shutil.rmtree(store)
    return True


def _scenario(name: str) -> tuple[Any, dict[str, Any]]:
    """The seed function and the run_workers options of a demo scenario."""
    if name == "quotes":
        from cairn import scenario_quotes as q

        return q.seed, {"work": q.WORK, "extra": [(a, n) for a, n, _ in q.EXTRA_WORKERS]}
    return seed, {}


def cmd_demo(args: argparse.Namespace) -> int:
    if not _fresh_store(args):
        return 2
    if args.serve:
        return _demo_serve(args)
    seed_fn, opts = _scenario(args.scenario)
    with Graph(args.store) as g:
        seed_fn(g)
        stats = run_workers(g, work_s=(args.work_ms if args.work_ms is not None else 5.0) / 1000, **opts)
        print(_report(g, stats))
    return 0


def _demo_serve(args: argparse.Namespace) -> int:
    """Seed, serve, and let the workers start after `--delay` seconds so the viewer can be opened first."""
    from cairn.server import port, serve

    work_s = (args.work_ms if args.work_ms is not None else 1500.0) / 1000

    def start_workers(tools, _events):  # type: ignore[no-untyped-def]
        time.sleep(args.delay)
        print("workers start", flush=True)
        stats = run_workers(g, work_s=work_s, claim=tools["claim_task"], **opts)
        print(_report(g, stats), flush=True)

    seed_fn, opts = _scenario(args.scenario)
    with Graph(args.store) as g:
        seed_fn(g)
        print(f"Cairn on http://localhost:{port()}/ (viewer), /mcp (agents). Workers start in {args.delay:g}s. Ctrl+C to stop.",
              flush=True)
        serve(g, os.environ.get("CAIRN_HOST", "127.0.0.1"), on_start=start_workers)
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    from cairn.server import port, serve

    with Graph(args.store) as g:
        print(f"Cairn on http://localhost:{port()}/ (viewer), /mcp (agents). Store: {args.store}. Ctrl+C to stop.",
              flush=True)
        serve(g, os.environ.get("CAIRN_HOST", "127.0.0.1"))
    return 0


def _midrun_snapshot() -> dict[str, Any]:
    """A frozen frame of the race: T-1 done, T-2 claimed, everything else waiting. Built in a temp store."""
    import tempfile

    from cairn.agents import EXTRA_WORKERS, Stats, _do_task
    from cairn.tasks import claim_task, ensure_agent

    with tempfile.TemporaryDirectory() as tmp, Graph(Path(tmp) / "store") as g:
        seed(g)
        for aid, name in EXTRA_WORKERS:
            ensure_agent(g, aid, name, "worker")
        for aid, tid in (("A-2", "T-1"), ("A-3", "T-2")):
            assert claim_task(g, aid, tid)["status"] == "claimed"
        # T-3 touches the file A-3 is working on: A-4 is refused, so T-3 stays todo
        assert claim_task(g, "A-4", "T-3")["reason"] == "artifact_collision"
        _do_task(g, "A-2", "T-1", Stats(), 0)  # A-2 finishes T-1; A-3 is still at work
        return export_snapshot(g)


def cmd_export(args: argparse.Namespace) -> int:
    if args.midrun:
        snap = _midrun_snapshot()
    else:
        with Graph(args.store) as g:
            snap = export_snapshot(g)
    out = Path(args.out or (DEFAULT_SNAPSHOT.with_name("snapshot-midrun.json") if args.midrun else DEFAULT_SNAPSHOT))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(snap, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {out}: {len(snap['nodes'])} nodes, {len(snap['edges'])} edges")
    return 0


HISTORY_STORE = DEFAULT_STORE.with_name("cairn-history")


def cmd_history(args: argparse.Namespace) -> int:
    """Rebuild the graph of how this repo was built, then export it for the viewer."""
    from cairn.history import build

    store = Path(args.store)
    if store.exists():
        shutil.rmtree(store)  # ponytail: the history store is always rebuilt from git + history/, never edited
    with Graph(store) as g:
        counts = build(g)
        snap = export_snapshot(g)
    out = Path(args.out)
    out.write_text(json.dumps(snap, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{store}: {counts}\nwrote {out}: {len(snap['nodes'])} nodes, {len(snap['edges'])} edges")
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    """Re-ask the installed Relate every fact this code was built on, then rebuild the history graph."""
    import datetime as dt
    import platform

    from cairn.history import ROOT
    from cairn.premises import relate_version, run_probes

    results = run_probes()
    for r in results:
        print(f"{r['status']:9} {r['id']:14} {r['observed']}")
    record = {"checked_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
              "relate": relate_version(), "os": platform.system(), "results": results}
    (ROOT / "history" / "premises.json").write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8")
    broken = [r["id"] for r in results if r["status"] in ("broken", "error")]
    print(f"\n{len(broken)} premise(s) no longer hold on relate {record['relate']}: {', '.join(broken) or 'none'}")
    if broken:
        print("see what rests on them: python -m cairn what-if " + broken[0])
    return cmd_history(args)


def cmd_what_if(args: argparse.Namespace) -> int:
    from cairn.queries import what_if

    with Graph(args.store) as g:
        w = what_if(g, args.premise)
    if "error" in w:
        print(f"unknown premise {args.premise}. Known: {', '.join(w['known'])}", file=sys.stderr)
        return 2
    print(f"If this stops being true: {w['statement']}  [{w['status']}, {w['source']}]")
    for d in w["decisions"]:
        print(f"  wave {d['wave']}  {d['id']}  {d['summary']}")
    print(f"  files to revisit: {', '.join(w['files']) or 'none'}")
    print(f"  tests to rerun:   {', '.join(w['tests_to_rerun']) or 'none (nothing tests it)'}")
    print(f"  agent work at risk: about {w['minutes_at_risk']} min and {w['eur_at_risk']} EUR (API equivalent)")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="cairn")
    sub = p.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("demo", help="seed the scenario and let 4 scripted workers race for the tasks")
    d.add_argument("--store", default=str(DEFAULT_STORE))
    d.add_argument("--fresh", action="store_true", help="wipe a non-default store first")
    d.add_argument("--work-ms", type=float, default=None,
                   help="simulated work time per task (default 5, or 1500 with --serve so the race is watchable)")
    d.add_argument("--serve", action="store_true", help="also run the daemon (viewer + MCP) while the workers race")
    d.add_argument("--delay", type=float, default=3.0, help="with --serve: seconds before the workers start")
    d.add_argument("--scenario", choices=["ratelimit", "quotes"], default="ratelimit",
                   help="ratelimit: agents build an API rate limiter; quotes: assistants answer an installer's quote requests")
    d.set_defaults(fn=cmd_demo)
    sv = sub.add_parser("serve", help="run the daemon that owns the store: HTTP, MCP at /mcp, viewer at /")
    sv.add_argument("--store", default=str(DEFAULT_STORE))
    sv.set_defaults(fn=cmd_serve)
    e = sub.add_parser("export", help="write a JSON snapshot of the store for the web viewer")
    e.add_argument("--store", default=str(DEFAULT_STORE))
    e.add_argument("--out", default=None, help="default: web/snapshot.json (web/snapshot-midrun.json with --midrun)")
    e.add_argument("--midrun", action="store_true", help="export a frozen mid-race frame instead of the store")
    e.set_defaults(fn=cmd_export)
    h = sub.add_parser("history", help="build the graph of how this repo was built (git + history/sessions.json)")
    h.add_argument("--store", default=str(HISTORY_STORE))
    h.add_argument("--out", default=str(DEFAULT_SNAPSHOT.with_name("history.json")))
    h.set_defaults(fn=cmd_history)
    v = sub.add_parser("verify", help="re-check every fact about Relate this code rests on, then rebuild the history")
    v.add_argument("--store", default=str(HISTORY_STORE))
    v.add_argument("--out", default=str(DEFAULT_SNAPSHOT.with_name("history.json")))
    v.set_defaults(fn=cmd_verify)
    w = sub.add_parser("what-if", help="what falls if a premise stops being true (e.g. P-writer)")
    w.add_argument("premise")
    w.add_argument("--store", default=str(HISTORY_STORE))
    w.set_defaults(fn=cmd_what_if)
    args = p.parse_args(argv)
    return args.fn(args)
