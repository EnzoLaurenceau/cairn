"""Premises are re-checked by probes, and what falls with one is the same in Python and in the browser."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from cairn.graph import Graph
from cairn.history import build
from cairn.premises import PREMISES, run_probes
from cairn.queries import what_if
from cairn.snapshot import export_snapshot

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def history(tmp_path_factory):
    with Graph(tmp_path_factory.mktemp("h") / "store") as g:
        build(g)
        yield g


def test_probes_answer_and_the_core_facts_hold() -> None:
    r = {x["id"]: x for x in run_probes()}
    assert set(r) == {p.id for p in PREMISES}
    # the facts the daemon's design rests on: if one of these flips, Cairn's own design must be revisited
    for pid in ("P-writer", "P-thread", "P-atomic", "P-prefilter"):
        assert r[pid]["status"] == "holds", r[pid]


def test_cascade_goes_through_decisions_resting_on_decisions(history) -> None:
    w = what_if(history, "P-writer")
    waves = {d["id"]: d["wave"] for d in w["decisions"]}
    assert waves["D-1"] == 1 and waves["D-2"] == 2  # the atomic claim rests on the daemon, which rests on the fact
    assert "cairn/server.py" in w["files"] and "tests/test_race.py" in w["tests_to_rerun"]
    assert w["eur_at_risk"] > 0


def test_unknown_premise(history) -> None:
    assert what_if(history, "P-nope")["error"] == "unknown_premise"


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_browser_and_python_agree_on_every_cascade(history, tmp_path) -> None:
    snap = tmp_path / "history.json"
    snap.write_text(json.dumps(export_snapshot(history)), encoding="utf-8")
    out = subprocess.run(["node", str(ROOT / "web" / "check.mjs"), str(snap)], capture_output=True, text=True, check=True).stdout
    wasm = json.loads(next(line for line in out.splitlines() if line.startswith("WHATIF "))[7:])
    for p in PREMISES:
        py = what_if(history, p.id)
        assert wasm[p.id]["decisions"] == [[d["id"], d["wave"]] for d in py["decisions"]], p.id
        assert wasm[p.id]["files"] == py["files"], p.id
        assert wasm[p.id]["tests"] == py["tests_to_rerun"], p.id
        assert wasm[p.id]["eur"] == py["eur_at_risk"], p.id
