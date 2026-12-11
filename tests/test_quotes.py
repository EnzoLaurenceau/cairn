"""The installer scenario: five assistants answer quote requests, then the supplier list moves."""
import pytest

from cairn import scenario_quotes as q
from cairn.agents import run_workers
from cairn.graph import Graph
from cairn.queries import what_if, why


@pytest.fixture(scope="module")
def quotes(tmp_path_factory):
    with Graph(tmp_path_factory.mktemp("q") / "store") as g:
        q.seed(g)
        stats = run_workers(g, work=q.WORK, extra=[(a, n) for a, n, _ in q.EXTRA_WORKERS])
        yield g, stats


def test_every_request_answered_once(quotes) -> None:
    g, stats = quotes
    rows = g.run("MATCH (t:Task) RETURN t.id AS id, t.status AS s")
    assert {r["s"] for r in rows} == {"done"}, rows
    assert sum(stats.won.values()) == len(rows)  # one winner per request, never two


def test_price_change_flags_the_quotes_built_on_the_old_list(quotes) -> None:
    g, _ = quotes
    w = what_if(g, "P-pricelist")
    paths = [x["path"] for x in w["quotes"]]
    assert paths == ["quotes/Q-1-namur.pdf", "quotes/Q-3-wavre.pdf",
                     "quotes/Q-4-andenne.pdf", "quotes/Q-5-jambes.pdf"]
    assert w["quotes_eur"] == 14200 + 16900 + 11400 + 15300


def test_a_quote_says_which_supplier_list_it_used(quotes) -> None:
    g, _ = quotes
    uris = [e["uri"] for e in why(g, "quotes/Q-1-namur.pdf")["decisions"][0]["evidence"]]
    assert "supplier/pricelist-2026-11-01.pdf" in uris
