"""One agent story over MCP, paced for the demo video (shot 2).

Start the daemon first, with no race so the story stays readable:
    python -m cairn demo --serve --store <throwaway dir> --fresh --delay 100000
then:
    python scripts/shot_story.py            # --pause 3 between steps by default
"""

from __future__ import annotations

import argparse
import asyncio
import json
import time

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

FILE = "docs/adr-rate-limit.md"


def show(title: str, res: dict, keep: tuple[str, ...] = ()) -> None:
    # Only the fields the voice-over talks about: a full get_context does not fit on screen.
    body = {k: res[k] for k in keep if k in res} if keep else res
    print(f"\n\033[1m> {title}\033[0m")
    print(json.dumps(body, indent=2, ensure_ascii=False))


async def call(s: ClientSession, name: str, **args) -> dict:
    r = await s.call_tool(name, args)
    if r.structuredContent is not None:
        return r.structuredContent.get("result", r.structuredContent)
    return json.loads(r.content[0].text)


async def story(url: str, pause: float) -> None:
    async with streamable_http_client(url) as (read, write, _):
        async with ClientSession(read, write) as s:
            await s.initialize()
            steps = [
                ("claude-1 claims T-2", call(s, "claim_task", agent_id="claude-1", task_id="T-2"), ()),
                ("claude-2 wants the same task", call(s, "claim_task", agent_id="claude-2", task_id="T-2"), ()),
            ]
            for title, coro, keep in steps:
                show(title, await coro, keep)
                time.sleep(pause)
            dec = await call(s, "record_decision", agent_id="claude-1", task_id="T-2",
                             summary="Use a token bucket: 100 requests per minute, bursts of 20",
                             rationale="Bursty clients stay usable; a fixed window would reject them at each reset",
                             artifact=FILE)
            show("claude-1 records a decision on " + FILE, dec)
            time.sleep(pause)
            ev = await call(s, "attach_evidence", decision_id=dec["decision"], kind="test",
                            uri="tests/test_limiter.py::test_burst_of_20_passes",
                            excerpt="burst of 20 accepted, request 21 answered 429")
            show("claude-1 attaches the proof", ev)
            time.sleep(pause)
            ctx = await call(s, "get_context", task_id="T-4")
            show("claude-2 asks for the context of T-4", ctx, ("decisions",))
            time.sleep(pause)
            show(f"why is {FILE} the way it is?", await call(s, "why", artifact_path=FILE))


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--url", default="http://127.0.0.1:7800/mcp")
    p.add_argument("--pause", type=float, default=3.0)
    a = p.parse_args()
    asyncio.run(story(a.url, a.pause))


if __name__ == "__main__":
    main()
