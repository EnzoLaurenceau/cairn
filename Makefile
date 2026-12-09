PY ?= python

.PHONY: test demo serve export proof bench web

test:
	$(PY) -m pytest tests/ -x -q

# Regenerates the committed store in data/cairn-store/
demo:
	$(PY) -m cairn demo

# Seeds, starts the daemon (viewer at http://localhost:7800, MCP at /mcp) and lets 4 workers race
demo-live:
	$(PY) -m cairn demo --serve

serve:
	$(PY) -m cairn serve

# web/snapshot.json (end of the race, from the committed store) and web/snapshot-midrun.json
export:
	$(PY) -m cairn export
	$(PY) -m cairn export --midrun

# Runs every Relate feature the README claims and prints the evidence (PASS/FAIL/SKIP per line)
proof:
	$(PY) scripts/proof.py

# 12 questions, 3 ways of building the context; the README table comes from this output
bench:
	$(PY) bench/run_bench.py --json bench/results.json
	$(PY) bench/run_bench.py --pad 10
	$(PY) bench/run_bench.py --pad 50

# Refresh the vendored Relate WASM and cytoscape in web/vendor/ from node_modules (npm install first)
web:
	cp node_modules/@relate/relate-wasm/relate.js node_modules/@relate/relate-wasm/relate_bg.wasm node_modules/@relate/relate-wasm/envelope.js web/vendor/
	cp -r node_modules/@relate/relate-wasm/snippets web/vendor/
	cp node_modules/cytoscape/dist/cytoscape.min.js web/vendor/
	node web/check.mjs
