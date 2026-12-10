"""`make proof`: runs every Relate feature Cairn claims, on a throwaway store, and prints the evidence.

Each README line under "How it uses Relate" points at one PASS line below. A step that cannot run on
this machine (no Relate CLI, no Chrome) prints SKIP with the reason; it never prints PASS.
Exit code 1 if any step fails.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from cairn.graph import Graph  # noqa: E402
from cairn.scenario import seed  # noqa: E402

failures: list[str] = []


def say(status: str, feature: str, evidence: str) -> None:
    print(f"{status:<5} {feature}: {evidence}", flush=True)
    if status == "FAIL":
        failures.append(feature)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def post(base: str, tool: str, **args) -> tuple[int, dict]:
    req = urllib.request.Request(f"{base}/tools/{tool}", json.dumps(args).encode(), {"content-type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, json.load(e)


def get(url: str) -> tuple[int, dict, bytes]:
    with urllib.request.urlopen(url, timeout=30) as r:
        body = r.read()
        return r.status, dict(r.headers), body


def find_relate() -> str | None:
    for c in (os.environ.get("CAIRN_RELATE"), shutil.which("relate"),
              str(Path.home() / "AppData/Local/Programs/relate/relate.exe"), str(Path.home() / ".relate/bin/relate")):
        if c and Path(c).exists():
            return c
    return None


def find_chrome() -> str | None:
    for c in (os.environ.get("CAIRN_CHROME"), shutil.which("google-chrome"), shutil.which("chromium"),
              r"C:\Program Files\Google\Chrome\Application\chrome.exe",
              r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
              "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"):
        if c and Path(c).exists():
            return c
    return None


def cli_count(relate: str, store: str, query: str, mode: str = "--read-only") -> int:
    """Run a one-row, one-column count through the Relate CLI and return the number."""
    out = subprocess.run([relate, "-d", store, mode, "--jsonl", query],
                         capture_output=True, text=True, timeout=60, check=True).stdout
    return int(next(json.loads(line) for line in out.splitlines() if line.startswith("{")).popitem()[1])


def step_race(base: str) -> None:
    n = 8
    results: list[tuple[int, dict]] = []
    barrier = threading.Barrier(n)

    def go(i: int) -> None:
        barrier.wait()
        results.append(post(base, "claim_task", agent_id=f"racer-{i}", task_id="T-1"))

    threads = [threading.Thread(target=go, args=(i,)) for i in range(n)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    won = [b for c, b in results if c == 200]
    lost = [b for c, b in results if c == 409]
    ok = len(won) == 1 and len(lost) == n - 1 and all(b["held_by"] == won[0]["agent"] and b["retryable"] for b in lost)
    say("PASS" if ok else "FAIL", "transaction concurrente (cairn/tasks.py)",
        f"{n} agents claim T-1 at once over HTTP: {len(won)} winner ({won[0]['agent'] if won else '-'}), "
        f"{len(lost)} conflicts, every loser told '{lost[0]['message'] if lost else '-'}'")


def step_mcp(url: str) -> None:
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    async def go() -> tuple[list[str], dict]:
        async with streamable_http_client(url) as (r, w, _):
            async with ClientSession(r, w) as s:
                await s.initialize()
                tools = [t.name for t in (await s.list_tools()).tools]
                res = await s.call_tool("claim_task", {"agent_id": "mcp-client", "task_id": "T-1"})
                return tools, res.structuredContent

    tools, res = asyncio.run(go())
    ok = len(tools) == 8 and res["status"] == "conflict"
    say("PASS" if ok else "FAIL", "serveur MCP streamable HTTP (cairn/server.py)",
        f"MCP client lists {len(tools)} tools; claim_task on the taken T-1 answers '{res.get('reason')}' held by {res.get('held_by')}")


def step_vector(base: str, won: str) -> None:
    ctx = post(base, "get_context", task_id="T-7")[1]
    top = ctx["top_k"]
    path = {x["id"]: x["provenance"] for x in ctx["decisions"] + ctx["evidence"]}
    first = post(base, "record_decision", agent_id=won, task_id="T-1",
                 summary="Keep the rate limit counters per API key in Redis with a fixed window expiry")[1]
    second = post(base, "record_decision", agent_id=won, task_id="T-1",
                  summary="Keep the rate limit counters per API key in process memory with a fixed window expiry")[1]
    flagged = second.get("contradicts", [])
    ok = bool(top) and 0 < top[0]["similarity"] <= 1 and any(c["id"] == first["decision"] for c in flagged)
    say("PASS" if ok else "FAIL", "SEARCH vectoriel + traversée (cairn/context.py)",
        f"get_context(T-7) ranks {len(top)} neighbours, best {top[0]['id']} at cosine {top[0]['similarity']} via '{path[top[0]['id']]}'; "
        f"a near-duplicate decision is flagged CONTRADICTS at cosine {flagged[0]['score'] if flagged else '-'}")


def step_live_read(relate: str, store: str, base: str, won: str) -> None:
    seen: list[int] = []
    stop = threading.Event()

    def reads() -> None:
        while not stop.is_set():
            seen.append(cli_count(relate, store, "MATCH (d:Decision) RETURN count(d) AS n", "--read-only=live"))
            time.sleep(0.2)

    t = threading.Thread(target=reads)
    t.start()
    for i in range(6):
        post(base, "record_decision", agent_id=won, task_id="T-1", summary=f"Live write number {i}: unrelated note {i * 7919}")
        time.sleep(0.6)
    stop.set()
    t.join()
    ok = len(seen) >= 3 and seen[-1] > seen[0] and seen == sorted(seen)
    say("PASS" if ok else "FAIL", "lecture live pendant l'écriture (relate --read-only=live)",
        f"second process counted Decisions while the daemon wrote: {seen[0]} -> {seen[-1]} over {len(seen)} reads, daemon never stopped")


def step_kill_and_clone(relate: str, store: str, proc: subprocess.Popen, base: str, tmp: Path) -> None:
    before = len(json.load(urllib.request.urlopen(f"{base}/graph"))["nodes"])
    proc.kill()  # TerminateProcess / SIGKILL: no shutdown code runs
    proc.wait(10)
    after = cli_count(relate, store, "MATCH (n) RETURN count(n) AS n")
    say("PASS" if after == before else "FAIL", "persistance après kill (WAL fsync)",
        f"daemon killed hard with {before} nodes; the store reopened by the Relate CLI holds {after}")
    rl = tmp / "cairn.rl"
    subprocess.run([relate, "clone", store, str(rl)], check=True, capture_output=True, timeout=120)
    cloned = cli_count(relate, str(rl), "MATCH (n) RETURN count(n) AS n")
    say("PASS" if cloned == before else "FAIL", "clone dossier -> fichier unique (relate clone)",
        f"relate clone wrote {rl.name} ({rl.stat().st_size // 1024} KiB); it answers {cloned} nodes, same as the directory")


def dump_dom(chrome: str, url: str, tmp: Path, wait_s: float = 90) -> str:
    """Headless Chrome prints the DOM once the page settled; it sometimes lingers after that, so we
    read the output file until the self-test result shows up, then stop the browser ourselves."""
    out_path = tmp / "dom.html"
    with open(out_path, "w", encoding="utf-8") as out:
        p = subprocess.Popen([chrome, "--headless=new", "--disable-gpu", "--no-sandbox", f"--user-data-dir={tmp / 'chrome'}",
                              "--virtual-time-budget=20000", "--dump-dom", url], stdout=out, stderr=subprocess.DEVNULL)
        deadline = time.monotonic() + wait_s
        try:
            while p.poll() is None and time.monotonic() < deadline:
                if 'id="selftest"' in out_path.read_text(encoding="utf-8", errors="replace"):
                    time.sleep(0.5)
                    break
                time.sleep(0.5)
        finally:
            if os.name == "nt":  # kill our own browser and its helpers, nothing else
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True)
            else:
                p.kill()
    return out_path.read_text(encoding="utf-8", errors="replace")


def step_wasm(tmp: Path) -> None:
    node = shutil.which("node")
    if not node:
        return say("SKIP", "viewer WASM", "node not installed")
    out = subprocess.run([node, str(ROOT / "web" / "check.mjs")], capture_output=True, text=True, timeout=120)
    lines = out.stdout.strip().splitlines()
    say("PASS" if out.returncode == 0 else "FAIL", "Relate WASM, mêmes requêtes sous node (web/graphdb.js)",
        f"{lines[0] if lines else out.stderr.strip()}; 6 ready-made queries ran")
    chrome = find_chrome()
    if not chrome:
        return say("SKIP", "viewer WASM dans un vrai navigateur", "no Chrome found (set CAIRN_CHROME)")
    port = free_port()
    web = subprocess.Popen([sys.executable, "-m", "http.server", str(port), "--directory", str(ROOT / "web")],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        time.sleep(1)
        dom = dump_dom(chrome, f"http://127.0.0.1:{port}/?selftest=1&snap=snapshot.json", tmp)
    finally:
        web.kill()
    m = re.search(r'<pre id="selftest"[^>]*>(.*?)</pre>', dom, re.S)
    if not m:
        return say("FAIL", "viewer WASM dans un vrai navigateur", "the page did not finish its self-test")
    r = json.loads(m.group(1))
    snap = json.loads((ROOT / "web" / "snapshot.json").read_text(encoding="utf-8"))
    ok = r["nodes"] == len(snap["nodes"]) and all(q["rows"] >= 0 for q in r["results"]) and not r["errors"]
    say("PASS" if ok else "FAIL", "viewer WASM dans Chrome (web/app.js)",
        f"headless Chrome loaded snapshot.json from python -m http.server: {r['nodes']} nodes drawn, "
        f"queries returned rows {[q['rows'] for q in r['results']]}, no JS error")


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="cairn-proof-"))
    store = str(tmp / "store")
    with Graph(store) as g:
        seed(g)
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    log = open(tmp / "server.log", "w")
    proc = subprocess.Popen([sys.executable, "-m", "cairn", "serve", "--store", store], cwd=ROOT,
                            env={**os.environ, "CAIRN_PORT": str(port)}, stdout=log, stderr=log)
    try:
        for _ in range(100):
            try:
                get(f"{base}/health")
                break
            except OSError:
                time.sleep(0.2)
        else:
            raise SystemExit(f"daemon did not start, see {tmp / 'server.log'}")
        step_race(base)
        won = next(e for e in json.load(urllib.request.urlopen(f"{base}/graph"))["events"] if e["kind"] == "claimed")["agent"]
        step_mcp(f"{base}/mcp")
        step_vector(base, won)
        code = get(f"{base}/viewer/")[0]
        say("PASS" if code == 200 else "FAIL", "le daemon sert le viewer (live)", f"GET /viewer/ -> {code}, GET /graph polled by app.js")
        relate = find_relate()
        if relate:
            step_live_read(relate, store, base, won)
            step_kill_and_clone(relate, store, proc, base, tmp)
        else:
            say("SKIP", "live-read, kill, clone", "Relate CLI not found (set CAIRN_RELATE)")
        step_wasm(tmp)
    finally:
        proc.kill()
        log.close()
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"\nproof: {'FAILED: ' + ', '.join(failures) if failures else 'all steps that ran passed'}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
