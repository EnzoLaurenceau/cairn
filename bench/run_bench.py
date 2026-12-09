"""`make bench`: how many tokens each way of giving an agent its context costs, and whether the answer is in it.

12 questions (bench/questions.json) are asked on the demo graph after a full workers run. For each question the
context is built three ways and counted with the same tokenizer:

  dump          the whole graph as JSON (embeddings left out)
  vector only   the 5 nearest decisions and 5 nearest evidence by cosine, no graph (Relate SEARCH)
  graph+vector  the Cairn tool an agent would call (get_context or why), i.e. traversal + vector top-K

"Answer found" means every expected fact (substring, case-insensitive) is in the context text. There is no
LLM in the loop: this measures what is SENT, and whether the needed facts are IN it. `--pad N` adds N
unrelated synthetic runs to show how each method scales.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from cairn.agents import run_workers  # noqa: E402
from cairn.embed import embed  # noqa: E402
from cairn.graph import Graph  # noqa: E402
from cairn.scenario import seed  # noqa: E402
from cairn.server import Events, build_tools  # noqa: E402
from cairn.snapshot import export_snapshot  # noqa: E402

try:
    import tiktoken

    _enc = tiktoken.get_encoding("cl100k_base")
    TOKENIZER = "tiktoken cl100k_base"

    def tokens(text: str) -> int:
        return len(_enc.encode(text))
except Exception:  # not installed, or its vocabulary cannot be fetched offline
    TOKENIZER = "characters / 4 (tiktoken unavailable)"

    def tokens(text: str) -> int:
        return math.ceil(len(text) / 4)

TOPICS = ["billing invoices", "search ranking", "email digests", "image uploads", "audit logs", "feature flags", "webhook retries",
          "session cookies", "report exports", "user avatars"]


def pad(g: Graph, runs: int) -> None:
    """Unrelated synthetic runs, one per call: 6 tasks, 6 decisions, 6 evidence each. Obviously fake text."""

    def work(run):  # type: ignore[no-untyped-def]
        for k in range(runs):
            topic = TOPICS[k % len(TOPICS)]
            run("CREATE (:Run {id: $r, goal: $g})", {"r": f"R-pad{k}", "g": f"Work on {topic}"})
            for i in range(6):
                tid, did, eid = f"T-pad{k}-{i}", f"D-pad{k}-{i}", f"E-pad{k}-{i}"
                text = f"Synthetic note {k}.{i} about {topic}: choose option {i} for module {k * 7 + i}"
                run("MATCH (r:Run {id: $r}) CREATE (t:Task {id: $t, title: $title, status: 'done', priority: 1, version: 1})-[:PART_OF]->(r) "
                    "CREATE (d:Decision {id: $d, summary: $s, rationale: $why, status: 'active', emb: $e})-[:ABOUT]->(t) "
                    "CREATE (:Evidence {id: $ev, kind: 'log', uri: $u, excerpt: $x, emb: $xe})-[:SUPPORTS]->(d)",
                    {"r": f"R-pad{k}", "t": tid, "title": f"Step {i} of {topic}", "d": did, "s": text,
                     "why": f"Because the {topic} module {k * 7 + i} needs it", "e": embed(text), "ev": eid,
                     "u": f"logs/pad{k}-{i}.log", "x": f"measured value {i * 13 + k} for {topic}", "xe": embed(f"measured value {i} {topic}")})

    g.atomic(work)


def vector_only(g: Graph, question: str) -> str:
    q = embed(question)
    dec = g.run("MATCH (d:Decision) SEARCH d IN (VECTOR INDEX dec_emb FOR $q LIMIT 5) SCORE AS sim "
                "RETURN d.id AS id, d.summary AS summary, d.rationale AS rationale", {"q": q})
    ev = g.run("MATCH (e:Evidence) SEARCH e IN (VECTOR INDEX ev_emb FOR $q LIMIT 5) SCORE AS sim "
               "RETURN e.id AS id, e.kind AS kind, e.uri AS uri, e.excerpt AS excerpt", {"q": q})
    return json.dumps({"decisions": dec, "evidence": ev}, separators=(",", ":"), ensure_ascii=False)


def found(text: str, expect: list[str]) -> bool:
    low = text.lower()
    return all(x.lower() in low for x in expect)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pad", type=int, default=0, help="add N unrelated synthetic runs to the graph")
    ap.add_argument("--json", type=Path, help="also write the numbers here")
    args = ap.parse_args()
    questions = json.loads((Path(__file__).parent / "questions.json").read_text(encoding="utf-8"))

    with tempfile.TemporaryDirectory() as tmp, Graph(Path(tmp) / "store") as g:
        seed(g)
        run_workers(g, work_s=0)
        if args.pad:
            pad(g, args.pad)
        nodes = g.run("MATCH (n) RETURN count(n) AS n")[0]["n"]
        tools = build_tools(g, Events())
        dump = json.dumps(export_snapshot(g), separators=(",", ":"), ensure_ascii=False)
        dump_tokens = tokens(dump)
        rows = []
        for q in questions:
            ask = dict(q["ask"])
            ctx = json.dumps(tools[ask.pop("tool")](**ask), separators=(",", ":"), ensure_ascii=False)
            vec = vector_only(g, q["question"])
            rows.append({"id": q["id"], "dump": (dump_tokens, found(dump, q["expect"])),
                         "vector": (tokens(vec), found(vec, q["expect"])),
                         "graph": (tokens(ctx), found(ctx, q["expect"]))})

    print(f"graph: {nodes} nodes, tokenizer: {TOKENIZER}")
    print(f"{'':4} {'dump':>14} {'vector only':>14} {'graph+vector':>14}")
    for r in rows:
        print(f"{r['id']:4} " + " ".join(f"{r[m][0]:>9} {'yes' if r[m][1] else 'NO ':>3}" for m in ("dump", "vector", "graph")))
    summary = {}
    for m, label in (("dump", "dump of the whole graph"), ("vector", "vector only (top 5 + 5)"), ("graph", "graph + vector (Cairn tools)")):
        summary[m] = {"label": label, "mean_tokens": sum(r[m][0] for r in rows) / len(rows), "found": sum(r[m][1] for r in rows)}
    print(f"\n| method | mean tokens sent / question | answer found (of {len(rows)}) |\n|---|---|---|")
    for s in summary.values():
        print(f"| {s['label']} | {s['mean_tokens']:.0f} | {s['found']} |")
    ratio = summary["dump"]["mean_tokens"] / summary["graph"]["mean_tokens"]
    print(f"\ngraph+vector sends {ratio:.1f}x fewer tokens than the dump ({summary['graph']['found']}/{len(rows)} found vs {summary['dump']['found']}/{len(rows)})")
    if args.json:
        args.json.write_text(json.dumps({"nodes": nodes, "tokenizer": TOKENIZER, "summary": summary, "ratio_dump_over_graph": ratio,
                                         "per_question": rows}, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
