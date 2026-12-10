"""Premises: the facts about the tools that this code was built on, each with a probe.

A decision is only as true as the facts under it. SPIKE.md recorded those facts
for Relate 1.6.0 on one machine; nothing re-checked them since. Here every fact
is a `Premise` with a `probe()` that asks the installed Relate again and reports
what it saw. A fact with no probe stays `unprobed`: a stone nobody can test.

`cairn verify` runs the probes and writes the verdicts into the history graph,
dated and stamped with the Relate version. `cairn what-if <premise>` (and the
viewer) shows what falls if a premise stops being true.
"""

from __future__ import annotations

import importlib.metadata
import os
import shutil
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import relate

Probe = Callable[[Path], tuple[bool, str]]


def _vec(i: int) -> list[float]:
    v = [0.0] * 8
    v[i] = 1.0
    return v


def probe_single_writer(tmp: Path) -> tuple[bool, str]:
    a = relate.connect(str(tmp / "s"))
    try:
        b = relate.connect(str(tmp / "s"))
        b.close()
        return False, "a second connection to the same store opened"
    except relate.OperationalError as exc:
        locked = "storage locked" in str(exc)  # the message carries a local path: report the kind, not the text
        return locked, "second connection refused: storage locked (.relate.writer)" if locked else f"refused: {type(exc).__name__}"
    finally:
        a.close()


def probe_thread_affine(tmp: Path) -> tuple[bool, str]:
    db = relate.connect(":memory:")
    seen: list[str] = []

    def other() -> None:
        try:
            list(db.execute("RETURN 1 AS x"))
            seen.append("query from another thread worked")
        except relate.ProgrammingError as exc:
            seen.append(f"ProgrammingError: {str(exc)[:70]}")

    t = threading.Thread(target=other)
    t.start()
    t.join()
    db.close()
    return seen[0].startswith("ProgrammingError"), seen[0]


def probe_no_begin(tmp: Path) -> tuple[bool, str]:
    db = relate.connect(":memory:")
    try:
        list(db.execute("BEGIN"))
        begin = "BEGIN accepted"
    except relate.Error:
        begin = "BEGIN is a parse error"
    is_attr = not callable(getattr(type(db), "autocommit", None)) and isinstance(db.autocommit, bool)
    db.close()
    return begin.endswith("error") and is_attr, f"{begin}; autocommit is {'a bool attribute' if is_attr else 'not a bool attribute'}"


def probe_atomic_claim(tmp: Path) -> tuple[bool, str]:
    db = relate.connect(":memory:")
    db.execute("CREATE (:Task {id: 'T', status: 'todo'})")
    wins = sum(len(list(db.execute("MATCH (t:Task {id: 'T'}) WHERE t.status = 'todo' "
                                   "SET t.status = 'claimed' RETURN t.id AS id"))) for _ in range(20))
    db.close()
    return wins == 1, f"{wins} winner out of 20 claims"


def probe_prefilter(tmp: Path) -> tuple[bool, str]:
    db = relate.connect(":memory:")
    db.execute("CREATE VECTOR INDEX p_emb IF NOT EXISTS FOR (d:D) ON (d.emb) "
               "OPTIONS {indexConfig: {`vector.dimensions`: 8, `vector.similarity_function`: 'cosine'}}")
    for i in range(3):
        db.execute("CREATE (:D {i: $i, emb: $e})", {"i": i, "e": _vec(i)})
    rows = list(db.execute("MATCH (d:D) SEARCH d IN (VECTOR INDEX p_emb FOR $q LIMIT 1) SCORE AS s "
                           "WHERE d.i <> 0 RETURN d.i AS i", {"q": _vec(0)}))
    db.close()
    return len(rows) == 1, f"LIMIT 1 then WHERE excluding the best match returned {len(rows)} row"


def probe_temporal(tmp: Path) -> tuple[bool, str]:
    # One sample is not enough: relate 1.6.0 returns a Temporal most of the time and a datetime otherwise.
    db = relate.connect(":memory:")
    kinds: dict[str, int] = {}
    for _ in range(200):
        db.execute("MATCH (n:N) DELETE n")
        db.execute("CREATE (:N {at: datetime()})")
        kind = type(dict(list(db.execute("MATCH (n:N) RETURN properties(n) AS p"))[0])["p"]["at"]).__name__
        kinds[kind] = kinds.get(kind, 0) + 1
    db.close()
    seen = ", ".join(f"{k} {n}/200" for k, n in sorted(kinds.items()))
    return "Temporal" in kinds, f"properties(n).at was {seen}"


def probe_cli_off_path(tmp: Path) -> tuple[bool, str]:
    if os.name != "nt":
        return False, "not Windows: the premise does not apply here"
    on_path = shutil.which("relate") is not None
    return not on_path, "relate is on the PATH" if on_path else "relate is not on the PATH"


@dataclass(frozen=True)
class Premise:
    id: str
    statement: str
    spike_marker: str  # phrase of SPIKE.md where the fact was first observed
    probe: Probe | None


PREMISES = [
    Premise("P-writer", "A Relate store accepts a single writer", "un seul writer", probe_single_writer),
    Premise("P-thread", "A Relate connection only works on the thread that opened it", "thread-affines", probe_thread_affine),
    Premise("P-nobegin", "Cypher has no BEGIN; transactions go through autocommit, an attribute", "attribut booléen", probe_no_begin),
    Premise("P-atomic", "A conditional SET claims a task for exactly one caller", "exactement 1 gagnant", probe_atomic_claim),
    Premise("P-prefilter", "A WHERE after SEARCH ... SCORE filters before the LIMIT", "pré-filtre", probe_prefilter),
    Premise("P-temporal", "properties(n) can return a datetime as a Temporal object, which json cannot encode", "Temporal", probe_temporal),
    Premise("P-cli-path", "The Windows installer leaves relate off the PATH", "LOCALAPPDATA", probe_cli_off_path),
    # Observed once, no probe yet: the graph shows them as stones nobody can test.
    Premise("P-index-name", "An unnamed vector index cannot be queried by name", "sans nom marche", None),
    Premise("P-mcp-mount", "A mounted FastMCP app needs its lifespan started by the parent app", "se monte en dernier", None),
    Premise("P-wasm-labels", "Relate WASM cannot take a label or relationship type as a parameter", "UNWIND", None),
]


def relate_version() -> str:
    return importlib.metadata.version("relate-db")


def run_probes() -> list[dict[str, object]]:
    """Ask the installed Relate again. Each probe gets its own scratch folder."""
    results = []
    for p in PREMISES:
        if p.probe is None:
            results.append({"id": p.id, "status": "unprobed", "observed": "no probe"})
            continue
        tmp = Path(tempfile.mkdtemp(prefix="cairn-probe-"))
        try:
            holds, observed = p.probe(tmp)
            status = "holds" if holds else "broken"
        except Exception as exc:  # a probe that crashes proves nothing either way
            status, observed = "error", f"{type(exc).__name__}: {str(exc)[:80]}"
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        results.append({"id": p.id, "status": status, "observed": observed})
    return results


if __name__ == "__main__":
    for r in run_probes():
        print(f"{r['status']:9} {r['id']:14} {r['observed']}")
