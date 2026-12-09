# BUILD-1 — Serveur MCP + viewer web (Day 1 du PLAN.md)

Tu prolonges **Cairn** (hackathon "Relate by Neo4j", deadline dans 2 jours). Le core existe déjà
(`cairn/graph.py`, `tasks.py`, `context.py`, `embed.py`, `scenario.py`, `agents.py`, `cli.py`, tests verts).
Lis d'abord `PLAN.md` (§1 architecture, §2 arborescence), `SPIKE.md` (découvertes Relate) et le code existant.

## PÉRIMÈTRE

### 1. `cairn/server.py` — daemon FastAPI unique (propriétaire du store)
- Un seul processus ouvre `data/cairn-store/` (cf. SPIKE : un seul writer). Tous les agents sont clients.
- Endpoints HTTP JSON + **serveur MCP streamable HTTP** sur `/mcp` (paquet `mcp`, streamable-http) :
  `claim_task(agent_id, task_id)`, `release_task`, `complete_task`, `record_decision(agent_id, summary, rationale, task_id?, artifact?)`,
  `attach_evidence(decision_id, kind, uri, excerpt)`, `get_context(task_id)`, `why(artifact_path)`, `whats_blocking(task_id)`.
- Chaque outil = transaction courte via le core (autocommit=False + commit/rollback). Réponses JSON compactes,
  erreurs explicatives ("retriable" quand 0 ligne sur claim = course perdue, avec le nom du gagnant).
- `GET /graph` : snapshot JSON (nœuds + arêtes) pour le viewer. `GET /health`.
- Un verrou interne (threading.Lock) sérialise les écritures — les workers sont threads dans ce processus.
- Port 7800 par défaut (configurable par variable d'env CAIRN_PORT).

### 2. `web/` — viewer statique WASM (sans serveur ni installation)
- `index.html` + `app.js` vanilla : charge `snapshot.json` (export `cairn export`), dessine le graphe avec
  cytoscape.js (CDN), et exécute du Cypher **dans l'onglet** via `@relate/relate-wasm` (fichiers vendorisés
  dans `web/vendor/` depuis node_modules — pas de build, pas de CDN pour le wasm).
- Le viewer construit le graphe dans Relate WASM (UNWIND CREATE depuis snapshot.json) pour les requêtes locales.
- 6 boutons de requêtes prêtes : « qui travaille sur quoi », « pourquoi ce fichier », « tâches bloquées »,
  « décisions en conflit », « chemin tâche → preuve », « contexte de T-5 » + une zone Cypher libre.
- Bouton « se connecter au daemon » : interroge `GET /graph` toutes les s (mode live, les CLAIMED apparaissent)
  — fonctionne quand `cairn serve` tourne, la page reste utile sans (snapshot).

### 3. `cairn/cli.py` — ajouter `cairn serve` (uvicorn) et `cairn demo --serve` (seed + workers + serveur).

### 4. Tests
- `tests/test_server.py` : TestClient FastAPI — claim via HTTP → conflict au second claim ; get_context renvoie provenance ; /graph a nœuds+arêtes.
- `tests/test_mcp.py` : le serveur MCP s'initialise et expose les outils (si le paquet `mcp` le permet en test ; sinon smoke du transport).
- pytest vert, `git add -A && git commit && git push` à la fin.

## RÈGLES
- Mêmes conventions que le core (type hints, conventional commits). Python 3.13.
- Dépendances ajoutées : `fastapi`, `uvicorn`, `mcp`, `httpx` (tests). Pinner dans pyproject.
- Le viewer doit fonctionner en `python -m http.server` depuis `web/` (vérifier au moins que la page charge
  sans erreur JS via node si possible, sinon documenter la vérification manuelle).
- Si le MCP streamable HTTP résiste : repli = endpoints HTTP seuls + un script `examples/mcp_client.py`
  qui montre le branchement d'un agent, et le README le dit franchement.
- Pousser sur main quand c'est vert.

## AJOUTS DELUSIONAL (voir DELUSIONAL.md — la barre est 1er prix, pas top 3)
- `make proof` : un script unique qui DÉMONTRE chaque fonctionnalité Relate annoncée —
  transaction concurrente (1 gagnant), SEARCH vectoriel, live-read pendant écriture,
  clone dir→.rl, viewer WASM qui charge. Chaque ligne du README « how it uses Relate »
  pointe vers la sortie de `make proof`. Zéro claim non exécutable.
- `bench/` : `questions.json` (12 questions « pourquoi / qu'est-ce qui bloque » avec réponses
  attendues sur le graphe seed) + runner `make bench` qui mesure les tokens envoyés pour
  3 méthodes (dump de tout le graphe | vecteur seul | graphe+vecteur) et la bonne réponse
  trouvée. Le tableau du README vient de CE script uniquement — chiffres réels ou ligne retirée.
- Le viewer live (poll `/graph` chaque seconde) fait partie du livrable : les CLAIMED qui
  apparaissent et les conflits en rouge sont le plan fort de la vidéo.
- La property test de course vise 10 000 interleavings (cf. DELUSIONAL.md) — si elle est
  encore à 200 dans le core, la monter.
