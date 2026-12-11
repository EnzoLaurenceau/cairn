"""Deterministic seed: a heating installer's week of quote requests.

Entirely invented, like scenario.py: the company, the customers, the prices and the
supplier email are demo data. What is real is what Cairn does with them.

Assistants answer quote requests. Each quote rests on facts that expire (the supplier's
price list, the technical visit). Those facts are Premise nodes; when one stops being
true, `whatIf` in the viewer shows which quotes fall and how many euros they carry.
"""

from __future__ import annotations

from typing import Any

from cairn.graph import Graph
from cairn.tasks import ensure_agent

RUN_ID = "R-Q"
GOAL = "Answer this week's quote requests · demo installer near Namur (invented data)"

AGENTS = [("A-1", "Marc (owner)", "human"), ("A-2", "assistant-email", "worker"), ("A-3", "assistant-webform", "worker")]
EXTRA_WORKERS = [("A-4", "assistant-phone", "worker"), ("A-5", "assistant-whatsapp", "worker")]

PRICE_LIST = "supplier/pricelist-2026-11-01.pdf"

# id, title, priority (1 = first), depends on, quote file, quote amount in euros (VAT included)
TASKS = [
    ("Q-1", "Heat pump quote, 4-facade house, 160 m2, Namur (web form)", 1, [], "quotes/Q-1-namur.pdf", 14200),
    ("Q-2", "Solar panels quote, 6 kWp, Gembloux (email)", 1, [], "quotes/Q-2-gembloux.pdf", 9800),
    ("Q-3", "Heat pump to replace an oil boiler, Wavre (phone)", 1, [], "quotes/Q-3-wavre.pdf", 16900),
    ("Q-4", "Hybrid heat pump, Andenne (WhatsApp)", 2, [], "quotes/Q-4-andenne.pdf", 11400),
    ("V-5", "Technical visit before quoting, Jambes", 2, [], "visits/V-5-jambes.md", None),
    ("Q-5", "Heat pump quote, Jambes (after the visit)", 3, ["V-5"], "quotes/Q-5-jambes.pdf", 15300),
    ("Q-6", "Solar panels and battery, Ciney (email)", 3, [], "quotes/Q-6-ciney.pdf", 13100),
    ("F-7", "Follow up the heat pump quotes sent this week", 4, ["Q-1", "Q-3", "Q-4"], "followups/week-50.md", None),
]

# Facts the quotes rest on. Status is what the last check saw (here: written by the seed).
PREMISES = [
    ("P-pricelist", "The supplier price list of 1 November 2026 is still valid", "broken",
     "supplier email of 9 Dec 2026: air-water units +6% from 1 Jan 2027 (demo data)"),
    ("P-visit", "The measurements from the technical visit in Jambes are current", "holds",
     "visit report V-5, 3 Dec 2026 (demo data)"),
    ("P-vat", "6% VAT applies: renovation of a home older than 10 years", "holds",
     "customer declaration attached to each request (demo data)"),
]

# What each assistant "decides" and "proves". Same shape as agents.WORK, plus the premises
# each decision rests on. The LLM is simulated; the graph calls are real.
WORK: dict[str, dict[str, Any]] = {
    "Q-1": {
        "decisions": [("Quote 14,200 EUR: 8 kW air-water heat pump at the 1 November list price, radiators kept",
                       "160 m2 well insulated house: 8 kW covers the heat loss measured on the form", "quotes/Q-1-namur.pdf", None)],
        "evidence": [("report", PRICE_LIST, "8 kW air-water unit, list price of 1 November 2026", True),
                     ("photo", "requests/Q-1-namur/boiler-room.jpg", "boiler room photo sent with the web form", True)],
        "premises": ["P-pricelist", "P-vat"],
    },
    "Q-2": {
        "decisions": [("Quote 9,800 EUR: 6 kWp, 14 panels on the south roof",
                       "South-facing roof, no shade on the customer's photos", "quotes/Q-2-gembloux.pdf", None)],
        "evidence": [("photo", "requests/Q-2-gembloux/roof.jpg", "south roof, no chimney shade", True)],
        "premises": ["P-vat"],
    },
    "Q-3": {
        "decisions": [("Quote 16,900 EUR: 11 kW heat pump replacing the oil boiler, tank removal included",
                       "Older house: the oil consumption of 2,400 litres a year points to 11 kW", "quotes/Q-3-wavre.pdf", None)],
        "evidence": [("report", PRICE_LIST, "11 kW air-water unit, list price of 1 November 2026", True),
                     ("log", "requests/Q-3-wavre/call-notes.md", "customer burns about 2,400 litres of oil a year", True)],
        "premises": ["P-pricelist", "P-vat"],
    },
    "Q-4": {
        "decisions": [("Quote 11,400 EUR: hybrid heat pump, the gas boiler stays as backup",
                       "Customer wants to keep the gas boiler installed in 2021", "quotes/Q-4-andenne.pdf", None)],
        "evidence": [("report", PRICE_LIST, "hybrid unit, list price of 1 November 2026", True)],
        "premises": ["P-pricelist", "P-vat"],
    },
    "V-5": {
        "decisions": [("Visit done: 190 m2, single glazing upstairs, 12 kW needed",
                       "Heat loss computed room by room during the visit", "visits/V-5-jambes.md", None)],
        "evidence": [("photo", "visits/V-5-jambes/upstairs-windows.jpg", "single glazing in both upstairs bedrooms", True)],
        "premises": [],
    },
    "Q-5": {
        "decisions": [("Quote 15,300 EUR: 12 kW heat pump sized on the Jambes visit",
                       "The visit measured 12 kW; the form alone said 9 kW", "quotes/Q-5-jambes.pdf", None)],
        "evidence": [("report", PRICE_LIST, "12 kW air-water unit, list price of 1 November 2026", True)],
        "premises": ["P-pricelist", "P-visit", "P-vat"],
    },
    "Q-6": {
        "decisions": [("Quote 13,100 EUR: 5 kWp and a 10 kWh battery",
                       "Customer is away during the day: the battery stores the midday output", "quotes/Q-6-ciney.pdf", None)],
        "evidence": [("log", "requests/Q-6-ciney/email.txt", "we both work in Brussels during the week", True)],
        "premises": ["P-vat"],
    },
    "F-7": {
        "decisions": [("Follow up Q-1, Q-3 and Q-4 by phone on Monday",
                       "Heat pump quotes are the largest of the week", "followups/week-50.md", None)],
        "evidence": [("log", "followups/week-50.md", "three calls planned, Monday 9:00 to 10:00", True)],
        "premises": [],
    },
}


def seed(g: Graph) -> None:
    def work(run):  # type: ignore[no-untyped-def]
        run("CREATE (:Run {id: $id, goal: $goal, started_at: datetime()})", {"id": RUN_ID, "goal": GOAL})
        for tid, title, prio, _, path, amount in TASKS:
            run("MATCH (r:Run {id: $r}) CREATE (t:Task {id: $id, title: $title, status: 'todo', "
                "priority: $p, version: 0})-[:PART_OF]->(r)", {"r": RUN_ID, "id": tid, "title": title, "p": prio})
            run("MATCH (t:Task {id: $id}) MERGE (f:Artifact {path: $path}) SET f.amount_eur = $a "
                "CREATE (t)-[:TOUCHES]->(f)", {"id": tid, "path": path, "a": amount})
        for tid, _, _, deps, _, _ in TASKS:
            for d in deps:
                run("MATCH (t:Task {id: $t}), (d:Task {id: $d}) CREATE (t)-[:DEPENDS_ON]->(d)", {"t": tid, "d": d})
        for pid, statement, status, observed in PREMISES:
            run("CREATE (:Premise {id: $id, statement: $s, source: 'demo data', probed: true, status: $st, "
                "observed: $obs})", {"id": pid, "s": statement, "st": status, "obs": observed})

    g.atomic(work)
    for aid, name, kind in AGENTS + EXTRA_WORKERS:
        ensure_agent(g, aid, name, kind)
