# SPIKE — Relate v1.6.0 (relate-db 1.6.0), 2026-12-09

Tous les tests exécutés pour de vrai sur cette machine (Windows 11, Python 3.13).

| # | Test | Résultat |
|---|---|---|
| 1 | CRUD Cypher Python + paramètres (`db.execute(q, {...})`) | ✅ OK |
| 2 | Persistance : `connect("./store")`, écrire, fermer, rouvrir | ✅ OK (tout est là) |
| 3 | Index vectoriel nommé + `SEARCH ... SCORE AS` + `db.index.vector.queryNodes` | ✅ OK (cosine 1.0 / 0.5 comme attendu) |
| 4 | Concurrence : 20 threads, 1 tâche | ✅ atomique — voir ci-dessous |
| 5 | Transactions explicites | ✅ API Python DB-API (pas de Cypher BEGIN) |
| 6 | `relate -d store --read-only=live` pendant écriture | ✅ OK — voir ci-dessous |
| 7 | `@relate/relate-wasm` | ✅ installe, exports `RelateDb`, `initSync`, `renderResult` (test navigateur = étape web) |
| 8 | `relate clone ./store ./x.rl` | ✅ OK, le `.rl` est interrogeable |

## Ce que le spike a appris (décisions de design)

### Concurrence (test 4) — LA découverte importante
- Les connexions Python sont **thread-affines** : `ProgrammingError: connection used from a thread other than the one that opened it`.
- Une connexion par thread sur le même store → **un seul writer** : `OperationalError: storage locked: ...\.relate.writer` pour les 19 perdants (le verrou est exclusif, fichier `.relate.writer`).
- Une fois le writer unique acquis, la prise de tâche atomique (`WHERE status='todo' SET status='claimed'`) donne **exactement 1 gagnant sur 20** — le invariant tient.
- **Décision** : architecture « un daemon propriétaire du store, tous les agents clients HTTP/MCP » (déjà dans le plan). La course de prise de tâche se joue à travers le daemon : les requêtes sont sérialisées, l'atomicité Cypher garantit 1 gagnant, les perdants reçoivent 0 ligne → le daemon renvoie une réponse `conflict` avec l'agent gagnant. Plan B (Bolt + driver neo4j) inutile pour la correction.

### Transactions (test 5)
- Pas de `BEGIN` / `START TRANSACTION` / `ROLLBACK` en Cypher (parse error).
- API Python DB-API : `db.autocommit` est un **attribut booléen** (pas une méthode !), puis `db.commit()` / `db.rollback()`.
- Vérifié : rollback annule (écriture disparue), commit persiste.

### Vector (test 3)
- `CREATE VECTOR INDEX name FOR (d:Decision) ON (d.emb) OPTIONS {indexConfig: {`vector.dimensions`: 64, `vector.similarity_function`: 'cosine'}}` — les clés dotted doivent être **backtickées**.
- Requête : `MATCH (d:Decision) SEARCH d IN (VECTOR INDEX name FOR $q LIMIT k) SCORE AS sim RETURN ...` (LIMIT obligatoire) ou `CALL db.index.vector.queryNodes('name', k, $q) YIELD node, score`.
- `CREATE VECTOR INDEX FOR (d:Decision) ON (d.emb)` sans nom marche mais l'index est inutilisable par `queryNodes` par nom → **toujours nommer les index**.
- La recherche est un flat scan exact (ADR-0256), pas d'ANN : parfait à notre échelle.

### Live read (test 6) — le plan fort de la démo
- `relate -d store --read-only=live "MATCH ..."` interroge le store **pendant qu'un autre processus écrit**, sans blocage, et voit les écritures engagées : comptes observés grandir en direct (7 → 9 → 11 → 12 pendant 12 écritures à 1/s).
- Le juge peut donc ouvrir un second terminal et regarder les agents écrire.

### Pièges rencontrés (pour la section « what we found » du README)
- Le verrou writer (`storage locked: .relate.writer`) peut survenir si un processus vient de lâcher le store (transitoire court observé) : les clients doivent retry/backoff.
- `db.autocommit` attribut vs méthode : API piégeuse.
- `relate telemetry off` pour désactiver la télémétrie dans les scripts de test.

### Versions épinglées
- `relate` CLI v1.6.0 (binaire vérifié signature ED25519), `relate-db==1.6.0`, `@relate/relate-wasm` (npm).

## Trouvé pendant le build (BUILD-0, 2026-12-09)

- **Une connexion partagée entre threads ne marche pas**, même avec un lock : `ProgrammingError ... thread-affine (DB-API threadsafety = 1)` dès qu'un autre thread l'utilise. Contournement dans `cairn/graph.py` : `Graph` possède UN thread dédié (`ThreadPoolExecutor(max_workers=1)`) qui ouvre et détient l'unique connexion ; tous les appelants lui envoient leur travail. La sérialisation vient de la construction, pas d'un lock. Les 4 workers de la démo et les 200 courses de `test_race.py` passent par là.
- **Le `WHERE` placé après `SEARCH ... SCORE AS sim` est un pré-filtre** : `LIMIT 1 ... WHERE d.id <> 0` renvoie le meilleur voisin restant, pas zéro ligne. C'est ce qui permet un « top-K parmi les voisins du graphe » en une seule requête (`get_context`).
- `CREATE CONSTRAINT ... IF NOT EXISTS` et `CREATE VECTOR INDEX ... IF NOT EXISTS` fonctionnent : le DDL se rejoue à chaque ouverture sans erreur.
- Les DDL passent aussi avec `db.autocommit = False` suivi de `db.commit()`.
- `properties(n)` renvoie les datetimes sous forme d'objets `Temporal` (pas de `datetime` Python) alors qu'une colonne `n.at` renvoie un `datetime`. Sans conversion, `json.dumps` échoue : normalisé dans `graph._run`.
- `DELETE c` après `SET` dans le même statement fonctionne (utilisé par `release_task`).
- Un `NOT EXISTS { (t)-[:TOUCHES]->(:Artifact)<-[:TOUCHES]-(o:Task)<-[:CLAIMED]-(x:Agent) WHERE ... }` à deux sauts est accepté : la collision d'artefact est une condition du même statement atomique que la prise de tâche.
- Un store dossier contient des fichiers de verrou (`.relate.lock`, `.relate.writer`) qui se retrouvent dans le dépôt ; ils ne gênent pas la réouverture.
- Windows : `make` n'est pas installé par défaut ; le Makefile se contente d'appeler `python -m ...`.

## Trouvé pendant le build (BUILD-1, 2026-12-09)

- **FastMCP + FastAPI** : `FastMCP.streamable_http_app()` se monte en dernier (`app.mount("/", mcp_app)`) pour que `/mcp` réponde sans redirection 307 ; son `session_manager.run()` doit être lancé dans le lifespan de FastAPI (un `Mount` ne lance pas le lifespan de la sous-app). `stateless_http=True, json_response=True` suffit pour Claude Code et le client Python officiel.
- Les outils MCP synchrones tournent **dans la boucle d'événements** : ils sont enveloppés dans `asyncio.to_thread` (le `Graph` bloque jusqu'à la réponse de son thread db).
- La protection anti DNS-rebinding de FastMCP ne connaît que les hôtes loopback : désactivée seulement quand `CAIRN_HOST` n'est pas loopback (Docker).
- **WASM** : `execute(query, paramsJson)` renvoie une enveloppe JSON (`error` non nul = échec, pas d'exception). `UNWIND $rows AS r CREATE (n:Label) SET n = r.props` charge un snapshot ; label et type de relation ne se paramètrent pas (regroupement côté JS, noms validés par regex). `relate.js` est un module ES : il faut un `package.json` `{"type":"module"}` à côté pour l'importer sous node.
- Le CLI `relate` n'est pas sur le PATH Windows après installation (`%LOCALAPPDATA%\Programs\relate\relate.exe`) : `scripts/proof.py` le cherche aussi là, ou via `CAIRN_RELATE`.
- Chrome headless `--dump-dom` imprime le DOM puis ne se termine pas toujours : `scripts/proof.py` lit le fichier jusqu'au résultat du self-test, puis arrête son propre Chrome.
- Les statuts « conflit » (course perdue) ne sont pas dans le graphe : un tampon mémoire de 200 événements dans le daemon alimente le viewer live (`/graph` -> `events`).
- Le bench honnête : sur le graphe de démo (41 nœuds) `get_context` n'est que 4,6x plus léger que le dump ; 10x n'est atteint qu'avec un historique d'environ 10 runs (voir README).
