# BUILD-1 log (2026-12-09)

Livré : `cairn/server.py` (HTTP + MCP /mcp, 8 outils, /graph + événements, /viewer), `cairn/queries.py` (why, whats_blocking),
`cairn serve`, `cairn demo --serve`, `cairn export --midrun`, `web/` (viewer cytoscape + Relate WASM vendorisé, 6 requêtes, mode live),
`scripts/proof.py` (make proof), `bench/` (make bench), tests HTTP et MCP.

Vérifié : pytest 27 verts (dont la race à 10 000), `scripts/proof.py` 9 PASS sur 9, viewer chargé dans Chrome headless (live compris :
6 prises gagnées, 194 courses perdues affichées pendant la course).

Écarts : pas de `threading.Lock` (le thread unique de `Graph` sérialise déjà) ; cytoscape vendorisé au lieu du CDN ;
bench : 4,6x sur le graphe de démo (cible 10x non atteinte), 18,9x avec 10 runs synthétiques, 76,3x avec 50 (voir README).
Non vérifié : session Claude Code réelle, Docker, clone propre ailleurs, GitHub Pages, CI.
