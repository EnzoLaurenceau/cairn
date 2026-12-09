Le cœur de Cairn est en place, `pytest` est vert (16 tests) et c'est poussé sur `main` (commit `e714c8f`).

Le store de démo `data/cairn-store/` est généré et commité (8 tâches `done`, 41 nœuds, 5 agents). Un clone propre le relit et repasse les 16 tests. J'ai ajouté un `.gitattributes` pour que git ne convertisse pas ses fins de ligne sous Windows.

- **Course :** sur la dernière démo, 8 prises gagnées et 21 conflits (17 « tâche déjà prise », 4 collisions sur un même fichier). Il n'y a eu aucune double prise. Qui gagne varie d'une exécution à l'autre, mais l'état final reste identique.
- **Contradiction :** la décision D-6 (worker-gamma, T-4) est signalée comme contredisant D-5, avec un cosine de 0.929.
- **Test de course :** il tient 200 itérations avec 6 threads. Quand je retire la garde `status = 'todo'`, il échoue (6 gagnants), donc il protège bien contre cette régression.
- **`make` absent :** il n'est pas installé sur cette machine. Je n'ai donc jamais lancé `make test`, `make demo` ni `make export` ; j'ai exécuté `python -m cairn demo` et `python -m cairn export` à la place, ce que les cibles du Makefile appellent.
- **Connexion thread-affine :** une connexion Relate partagée entre threads échoue, même avec un lock. `Graph` détient donc un thread dédié qui possède l'unique connexion, et tous les workers lui passent leurs requêtes.
- **Pré-filtre de `SEARCH` :** le `WHERE` placé après `SCORE AS` filtre avant le `LIMIT`, ce qui donne un top-K limité aux voisins du graphe en une seule requête.

Ces découvertes, plus quelques autres, sont dans la section « trouvé pendant le build » de `SPIKE.md`.

**Fichiers hors de mon périmètre :**
- **`tests/test_race.py` :** quelqu'un (ou un autre processus) a passé `ITERATIONS` de 200 à 10 000 sur le disque après mon commit. Je n'y ai pas touché et ce changement n'est pas commité. À 10 000 itérations la durée du test va nettement augmenter.
- **`BUILD-0.md`, `BUILD-1.md`, `claude-build0-log.md` :** ils ne sont pas commités. `BUILD-1.md` est apparu pendant la session et n'est pas de moi.

Le README est un simple placeholder (il est requis par `pyproject.toml`) ; le vrai README et la CI viennent après.
