"""The MCP endpoint, driven by the official MCP client over a real socket (uvicorn in a thread)."""

from __future__ import annotations

import asyncio
import socket
import threading
import time

import pytest
import uvicorn
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from cairn.graph import Graph
from cairn.scenario import seed
from cairn.server import create_app

TOOLS = {"claim_task", "release_task", "complete_task", "record_decision", "attach_evidence",
         "get_context", "why", "whats_blocking"}


@pytest.fixture()
def url(tmp_path):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    with Graph(tmp_path / "store") as g:
        seed(g)
        server = uvicorn.Server(uvicorn.Config(create_app(g), host="127.0.0.1", port=port, log_level="error"))
        t = threading.Thread(target=server.run, daemon=True)
        t.start()
        deadline = time.monotonic() + 10
        while not server.started:
            assert time.monotonic() < deadline, "uvicorn did not start"
            time.sleep(0.05)
        yield f"http://127.0.0.1:{port}/mcp"
        server.should_exit = True
        t.join(5)


async def _session(url: str, fn):
    async with streamable_http_client(url) as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()
            return await fn(session)


def test_mcp_lists_the_tools_with_descriptions(url) -> None:
    async def go(s):
        return (await s.list_tools()).tools

    tools = asyncio.run(_session(url, go))
    assert {t.name for t in tools} == TOOLS
    assert all(t.description for t in tools)
    claim = next(t for t in tools if t.name == "claim_task")
    assert set(claim.inputSchema["required"]) == {"agent_id", "task_id"}


def test_mcp_claim_race_and_context(url) -> None:
    async def go(s):
        a = await s.call_tool("claim_task", {"agent_id": "claude-code", "task_id": "T-1"})
        b = await s.call_tool("claim_task", {"agent_id": "A-3", "task_id": "T-1"})
        ctx = await s.call_tool("get_context", {"task_id": "T-7"})
        return a.structuredContent, b.structuredContent, ctx.structuredContent

    a, b, ctx = asyncio.run(_session(url, go))
    assert a["status"] == "claimed"
    assert b["status"] == "conflict" and b["held_by"] == "claude-code"
    assert ctx["task"]["id"] == "T-7" and ctx["decisions"]
