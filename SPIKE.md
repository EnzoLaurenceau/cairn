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
