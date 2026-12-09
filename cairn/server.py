"""`cairn serve`: the one process that owns the store. HTTP JSON + MCP on the same port.

Every tool is one short transaction through the core (`Graph.atomic` commits or rolls
back). `Graph` already runs all calls on a single thread, so HTTP handlers, MCP tools
and the demo workers are serialized without any extra lock (SPIKE.md).

    POST /tools/{name}   JSON body = tool arguments  (409 on a lost claim, body says who won)
    GET  /graph          snapshot {nodes, edges} + the latest claim events, for the live viewer
    GET  /health
    /mcp                 MCP streamable HTTP, same tools
    /viewer/             the static viewer (web/), so `cairn serve` is a one-stop demo
"""

from __future__ import annotations

import asyncio
import contextlib
import functools
import itertools
import os
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any, Callable

from fastapi import Body, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

from cairn import context, queries, tasks
from cairn.graph import Graph
from cairn.snapshot import export_snapshot

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
Tool = Callable[..., dict[str, Any]]


class Events:
    """The last claim outcomes, kept in memory only: lost races leave no trace in the graph."""

    def __init__(self, size: int = 200) -> None:
        self._items: deque[dict[str, Any]] = deque(maxlen=size)
        self._seq = itertools.count(1)

    def add(self, **fields: Any) -> None:
        self._items.append({"seq": next(self._seq), "ts": time.time(), **fields})

    def all(self) -> list[dict[str, Any]]:
        return list(self._items)


def _message(res: dict[str, Any]) -> str:
    """One sentence an agent can act on."""
    who = f"{res.get('held_by')} ({res.get('held_by_name')})" if res.get("held_by") else None
    reason = res.get("reason")
    if reason == "taken":
        return f"Lost the race: {who} already holds {res['task']}. Retriable: pick another ready task."
    if reason == "artifact_collision":
        return (f"{who} is working on {res['artifact']} through {res['other_task']}. "
                f"Retriable: take another task or wait for it to finish.")
    if reason == "dependencies":
        return f"{res['task']} waits for {', '.join(res['blocked_by'])}. Retriable once they are done."
    if reason == "done":
        return f"{res['task']} is already done. Not retriable."
    if reason == "retry":
        return "Another claim changed the graph at the same moment. Retriable: try again."
    if reason == "not_holder":
        return f"{res['agent']} does not hold {res['task']}, so it cannot change it."
    return f"{reason}: check agent_id and task_id."


def compact_context(ctx: dict[str, Any]) -> dict[str, Any]:
    """What an agent needs from get_context, without saying anything twice.

    top_k only ranks items already listed in `decisions` / `evidence`, so it carries ids and scores;
    evidence provenance starts at its decision (whose own provenance is listed with it)."""
    if "error" in ctx:
        return ctx
    out = dict(ctx)
    out["top_k"] = [{"kind": i["kind"], "id": i["id"], "similarity": i["similarity"]} for i in ctx["top_k"]]
    out["evidence"] = [{**e, "provenance": f"{e['decision']} <-{e['relation']}- {e['id']}"} for e in ctx["evidence"]]
    return out


def build_tools(g: Graph, events: Events) -> dict[str, Tool]:
    """The tools, as plain functions: the HTTP routes and the MCP server both call these."""

    def known(agent_id: str) -> None:
        # a Claude Code session has no registration step: its first call creates the agent
        if not g.run("MATCH (a:Agent {id: $id}) RETURN a.id AS id", {"id": agent_id}):
            tasks.ensure_agent(g, agent_id, agent_id, "agent")

    def explain(res: dict[str, Any]) -> dict[str, Any]:
        if res.get("status") not in ("claimed", "recorded", "attached", "todo", "done"):
            res["message"] = _message(res)
        return res

    def claim_task(agent_id: str, task_id: str) -> dict[str, Any]:
        """Claim a task atomically. Exactly one agent wins; the others get a conflict that names the winner."""
        known(agent_id)
        res = tasks.claim_task(g, agent_id, task_id)
        events.add(kind=res["status"], agent=agent_id, task=task_id, reason=res.get("reason"),
                   held_by=res.get("held_by"))
        return explain(res)

    def release_task(agent_id: str, task_id: str) -> dict[str, Any]:
        """Give a claimed task back (status todo again). Only the holder can."""
        return explain(tasks.release_task(g, agent_id, task_id))

    def complete_task(agent_id: str, task_id: str) -> dict[str, Any]:
        """Mark a claimed task done. Only the holder can. Unblocks the tasks that depend on it."""
        return explain(tasks.complete_task(g, agent_id, task_id))

    def record_decision(agent_id: str, summary: str, rationale: str = "", task_id: str | None = None,
                        artifact: str | None = None, supersedes: str | None = None) -> dict[str, Any]:
        """Record a decision about a task (default: the one this agent holds) and optionally a file.
        Flags `contradicts` when it is close to an active decision nearby; `supersedes` retires an old one."""
        known(agent_id)
        if task_id is None:
            held = g.run("MATCH (:Agent {id: $a})-[:CLAIMED]->(t:Task) WHERE t.status = 'claimed' "
                         "RETURN t.id AS id ORDER BY id", {"a": agent_id})
            if len(held) != 1:
                return {"status": "error", "reason": "task_id_required", "retryable": False,
                        "message": f"{agent_id} holds {len(held)} tasks: pass task_id."}
            task_id = held[0]["id"]
        return explain(context.record_decision(g, agent_id, task_id, summary, rationale, artifact, supersedes))

    def attach_evidence(decision_id: str, kind: str, uri: str, excerpt: str, supports: bool = True) -> dict[str, Any]:
        """Attach proof (kind: test | log | url | diff) to a decision. supports=false records a refutation."""
        return explain(context.attach_evidence(g, decision_id, kind, uri, excerpt, supports))

    def get_context(task_id: str, top_k: int = 5) -> dict[str, Any]:
        """Everything around a task: dependencies, active decisions, evidence, files, conflicts, and the
        top_k most similar decisions/evidence (ids and scores: the text is in `decisions` / `evidence`).
        Each decision, file and dependency carries `provenance`, the graph path that led to it."""
        return compact_context(context.get_context(g, task_id, top_k))

    def why(artifact_path: str) -> dict[str, Any]:
        """Why a file is the way it is: decisions about it, their evidence, who edited it."""
        return queries.why(g, artifact_path)

    def whats_blocking(task_id: str) -> dict[str, Any]:
        """What stops a task from being claimed: open dependencies and files held by other agents."""
        return queries.whats_blocking(g, task_id)

    fns = (claim_task, release_task, complete_task, record_decision, attach_evidence, get_context, why,
           whats_blocking)
    return {f.__name__: f for f in fns}


def _status_code(body: dict[str, Any]) -> int:
    if body.get("status") in ("conflict", "blocked"):
        return 409
    reason = str(body.get("reason") or body.get("error") or "")
    if reason.startswith("unknown"):
        return 404
    return 400 if body.get("status") == "error" or "error" in body else 200


def build_mcp(tools: dict[str, Tool], host: str) -> FastMCP:
    # DNS-rebinding protection only knows loopback hosts; behind Docker we bind 0.0.0.0
    loopback = host in ("127.0.0.1", "localhost", "::1")
    mcp = FastMCP("cairn", instructions=(
        "Shared task and decision graph for a team of agents. Claim a task before working on it, read "
        "get_context(task_id) first, record_decision for every choice, attach_evidence for its proof, "
        "complete_task when done. A conflict answer is normal: pick another task."),
        streamable_http_path="/mcp", stateless_http=True, json_response=True,
        transport_security=None if loopback else TransportSecuritySettings(enable_dns_rebinding_protection=False))
    for name, fn in tools.items():
        # tools run on a thread: Graph blocks until its db thread answers
        @functools.wraps(fn)
        async def run(*a: Any, _fn: Tool = fn, **kw: Any) -> dict[str, Any]:
            return await asyncio.to_thread(_fn, *a, **kw)

        mcp.add_tool(run, name=name, description=fn.__doc__)
    return mcp


def create_app(g: Graph, *, host: str = "127.0.0.1", on_start: Callable[[dict[str, Tool], Events], None] | None = None) -> FastAPI:
    events = Events()
    tools = build_tools(g, events)
    mcp = build_mcp(tools, host)
    mcp_app = mcp.streamable_http_app()  # creates mcp.session_manager

    @contextlib.asynccontextmanager
    async def lifespan(_: FastAPI):  # type: ignore[no-untyped-def]
        async with mcp.session_manager.run():
            if on_start:
                threading.Thread(target=on_start, args=(tools, events), name="cairn-on-start", daemon=True).start()
            yield

    app = FastAPI(title="Cairn", lifespan=lifespan)
    # read-only: GET from any origin so the viewer can be opened from a static host or `http.server`
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET"])

    @app.get("/health")
    def health() -> dict[str, Any]:
        n = g.run("MATCH (n) RETURN count(n) AS n")[0]["n"]
        return {"status": "ok", "nodes": n, "tools": sorted(tools)}

    @app.get("/graph")
    def graph() -> dict[str, Any]:
        return {**export_snapshot(g), "events": events.all(), "server_time": time.time()}

    @app.post("/tools/{name}")
    def call_tool(name: str, args: dict[str, Any] = Body(default_factory=dict)) -> JSONResponse:
        fn = tools.get(name)
        if fn is None:
            raise HTTPException(404, f"unknown tool {name!r}; available: {', '.join(sorted(tools))}")
        try:
            body = fn(**args)
        except TypeError as exc:  # missing or unexpected argument
            raise HTTPException(422, f"bad arguments for {name}: {exc}") from exc
        return JSONResponse(body, status_code=_status_code(body))

    @app.get("/", include_in_schema=False)
    def root() -> RedirectResponse:
        return RedirectResponse("/viewer/?live=1")

    if WEB_DIR.is_dir():
        app.mount("/viewer", StaticFiles(directory=WEB_DIR, html=True), name="viewer")
    app.mount("/", mcp_app)  # last: it answers /mcp and 404s the rest
    return app


def port() -> int:
    return int(os.environ.get("CAIRN_PORT", "7800"))


def serve(g: Graph, host: str = "127.0.0.1", on_start: Callable[[dict[str, Tool], Events], None] | None = None) -> None:
    import uvicorn

    uvicorn.run(create_app(g, host=host, on_start=on_start), host=host, port=port(), log_level="warning")
