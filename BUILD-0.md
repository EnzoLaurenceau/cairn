# BUILD-0 — Core Cairn (Day 0 du PLAN.md)

Tu construis le cœur de **Cairn**, le projet du hackathon "Relate by Neo4j" (deadline dans 3 jours).
CONTEXTE OBLIGATOIRE à lire d'abord, dans le répertoire courant :
- `PLAN.md` — le plan complet (schéma du graphe §1, arborescence §2, plan horaire §3).
- `SPIKE.md` — les résultats du spike Relate. RESPECTE ces découvertes :
  - connexions Python THREAD-AFFINES ; le store a UN SEUL writer (fichier `.relate.writer`) ;
  - design : **un daemon `cairn serve` propriétaire du store, tous les agents clients** ;
  - transactions = `db.autocommit` (ATTRIBUT booléen, pas méthode) + `db.commit()` / `db.rollback()` ;
  - index vectoriel : `CREATE VECTOR INDEX name FOR (d:Decision) ON (d.emb) OPTIONS {indexConfig: {`vector.dimensions`: 64, `vector.similarity_function`: 'cosine'}}` (clés dotted backtickées) ;
  - recherche : `MATCH (d:Decision) SEARCH d IN (VECTOR INDEX name FOR $q LIMIT k) SCORE AS sim RETURN ...` ;
  - prise de tâche atomique : `MATCH (t:Task {id:$tid}) WHERE t.status='todo' ... SET t.status='claimed' RETURN t.id` — 0 ligne = course perdue ;
  - `relate telemetry off` dans les scripts.

## PÉRIMÈTRE de cette session (le serveur MCP et le web viendront après, ne les fais pas)
1. `pyproject.toml` — paquet `cairn`, dépendance `relate-db==1.6.0` épinglée, licence MIT.
2. `cairn/graph.py` — connexion au store (directory `data/cairn-store/`), DDL : contraintes d'unicité (Task.id, Agent.id, Decision.id), index vectoriel nommé `dec_emb` (64 dim, cosine) sur `(d:Decision)` ON (d.emb), index vectoriel nommé `ev_emb` sur `(e:Evidence)` ON (e.emb). Fonctions d'exécution Cypher avec paramètres.
3. `cairn/tasks.py` — `claim_task(agent_id, task_id)` atomique (0 ligne → résultat conflict nommant l'agent détenteur via `MATCH (a)-[:CLAIMED]->(t)` si quelqu'un l'a ; vérifier aussi les collisions `TOUCHES` sur le même Artifact), `release_task`, `complete_task`. Transactions courtes (autocommit=False + commit/rollback).
4. `cairn/embed.py` — embedder déterministe local par hachage de mots (64 dim, normalisé, aucune clé API, aucun téléchargement), fonction `embed(text: str) -> list[float]`.
5. `cairn/context.py` — `get_context(db, task_id, top_k=5)` : traversée 2-3 sauts (dépendances, décisions actives, preuves, artefacts) + top-K vectoriel (SEARCH) parmi les décisions/preuves voisines, renvoie JSON avec chemin de provenance pour chaque élément. `record_decision(...)` qui pose l'arête `CONTRADICTS` si similarité cosine > 0.9 avec une décision active du même voisinage.
6. `cairn/scenario.py` — seed déterministe : un Run « ajouter un rate limiter à une API », 8 tâches avec DEPENDS_ON, 3 agents, décisions et preuves (embed via `embed.py`).
7. `cairn/agents.py` — 4 workers scriptés (THREADS DANS UN MÊME PROCESSUS = une seule connexion partagée entre les workers, exécution sérialisée par un lock interne — cf. SPIKE) qui se disputent les tâches, appellent claim/get_context, déposent décisions + preuves. Compteurs : gagnants/conflits.
8. `cairn/cli.py` — `python -m cairn demo` (seed + workers + rapport de course), `python -m cairn export` (snapshot JSON du store pour le viewer web ultérieur : nœuds + arêtes).
9. `tests/test_race.py` — 200 itérations : N workers, 1 tâche → exactement 1 gagnant, 0 double prise, état final cohérent. `tests/test_persist.py` — écrire, fermer, rouvrir, tout est là. `tests/test_context.py` — get_context renvoie les dépendances et la provenance.
10. `Makefile` — `make test` (pytest), `make demo`, `make export`.

## RÈGLES
- Python 3.13, `pytest` vert à la fin de la session : lance `python -m pytest tests/ -x -q` et itère jusqu'au vert.
- Le store de démo `data/cairn-store/` doit être GÉNÉRÉ par `make demo` puis commité (il sera inspecté par les juges). Écris-le à la fin quand les tests sont verts.
- Conventions : conventional commits, code typé (type hints), pas de dépendance inutile.
- Windows/git-bash : chemins via pathlib.
- Commit et push sur main quand pytest est vert (repo : le répertoire courant est déjà un repo git avec remote origin).
- Si une fonctionnalité de Relate résiste malgré SPIKE.md, contourne proprement et note-le dans `SPIKE.md` section « trouvé pendant le build ».
