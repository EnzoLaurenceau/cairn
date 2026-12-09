"""Connection to the Relate store, schema (DDL) and Cypher execution.

Relate connections are thread-affine and a store has exactly one writer
(`.relate.writer`, see SPIKE.md). `Graph` therefore owns ONE dedicated thread
that holds the only connection; every caller, from any thread, sends its work
to that thread. Calls are serialized by construction, which is what the future
`cairn serve` daemon will do for its HTTP/MCP clients.
"""

from __future__ import annotations

import datetime as dt
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, TypeVar

import relate

T = TypeVar("T")

DEFAULT_STORE = Path(__file__).resolve().parent.parent / "data" / "cairn-store"
EMB_DIM = 64

SCHEMA = [
    "CREATE CONSTRAINT task_id IF NOT EXISTS FOR (t:Task) REQUIRE t.id IS UNIQUE",
    "CREATE CONSTRAINT agent_id IF NOT EXISTS FOR (a:Agent) REQUIRE a.id IS UNIQUE",
    "CREATE CONSTRAINT decision_id IF NOT EXISTS FOR (d:Decision) REQUIRE d.id IS UNIQUE",
    "CREATE CONSTRAINT run_id IF NOT EXISTS FOR (r:Run) REQUIRE r.id IS UNIQUE",
    "CREATE CONSTRAINT evidence_id IF NOT EXISTS FOR (e:Evidence) REQUIRE e.id IS UNIQUE",
    "CREATE CONSTRAINT artifact_path IF NOT EXISTS FOR (f:Artifact) REQUIRE f.path IS UNIQUE",
    # Index names are mandatory: an unnamed index cannot be used by name (SPIKE.md).
    "CREATE VECTOR INDEX dec_emb IF NOT EXISTS FOR (d:Decision) ON (d.emb) "
    f"OPTIONS {{indexConfig: {{`vector.dimensions`: {EMB_DIM}, `vector.similarity_function`: 'cosine'}}}}",
    "CREATE VECTOR INDEX ev_emb IF NOT EXISTS FOR (e:Evidence) ON (e.emb) "
    f"OPTIONS {{indexConfig: {{`vector.dimensions`: {EMB_DIM}, `vector.similarity_function`: 'cosine'}}}}",
]

Run = Callable[..., list[dict[str, Any]]]


def _open(path: str, retry_s: float) -> Any:
    """Open the store; retry while another process just released the writer lock."""
    deadline = time.monotonic() + retry_s
    while True:
        try:
            db = relate.connect(path)
            db.autocommit = False  # attribute, not a method (SPIKE.md)
            return db
        except relate.OperationalError as exc:
            if "storage locked" not in str(exc) or time.monotonic() >= deadline:
                raise
            time.sleep(0.1)


def _plain(v: Any) -> Any:
    """Make a value JSON-friendly: datetimes become ISO text, containers are walked."""
    if isinstance(v, dict):
        return {k: _plain(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_plain(x) for x in v]
    if isinstance(v, (dt.datetime, dt.date)):
        return v.isoformat()
    if type(v).__name__ == "Temporal":  # what properties(n) returns for a datetime
        return v.text
    return v


def _run(db: Any, query: str, params: dict[str, Any] | None) -> list[dict[str, Any]]:
    return [_plain(dict(row)) for row in db.execute(query, params or {})]


class Graph:
    """The Cairn store. Safe to call from any thread."""

    def __init__(self, path: str | Path = DEFAULT_STORE, *, retry_s: float = 5.0) -> None:
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="cairn-db")
        self._db = self._pool.submit(_open, self.path, retry_s).result()
        self.atomic(lambda run: [run(stmt) for stmt in SCHEMA])

    def run(self, query: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        """One Cypher statement with parameters, committed on success."""
        return self.atomic(lambda run: run(query, params))

    def atomic(self, work: Callable[[Run], T]) -> T:
        """Run `work(run)` as ONE short transaction: commit on return, rollback on error."""

        def job() -> T:
            try:
                result = work(lambda q, p=None: _run(self._db, q, p))
                self._db.commit()
                return result
            except BaseException:
                self._db.rollback()
                raise

        return self._pool.submit(job).result()

    def close(self) -> None:
        if self._pool is None:
            return
        self._pool.submit(self._db.close).result()
        self._pool.shutdown()
        self._pool = None  # type: ignore[assignment]

    def __enter__(self) -> "Graph":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
