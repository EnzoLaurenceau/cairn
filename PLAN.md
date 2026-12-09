# PLAN DE BATAILLE : Relate by Neo4j Hackathon (solo, ~2,5 jours de travail)

Deadline : **ven 11 déc 2026, 18:00 PST = sam 12 déc 03:00 à Paris**. Cible de dépôt : **ven 11 déc 21:00 Paris** (12:00 PST). Les 6 heures entre les deux sont une assurance contre Devpost qui rame, pas du temps de travail.

Calendrier (heure de Paris) :
- Day 0 : mer 9 déc, 18:00 à 00:00
- Day 1 : jeu 10 déc, journée complète
- Day 2 : ven 11 déc, 08:00 à 14:00
- Day 3 : ven 11 déc, 14:00 au dépôt

Il n'y a pas trois journées pleines. Il y en a deux et demie, donc le périmètre est coupé en conséquence.

---

## 1. Le projet : **Cairn**, le graphe de contexte partagé et transactionnel pour équipes d'agents IA

Un cairn est un tas de pierres que les randonneurs laissent pour balisage : chaque agent y dépose ce qu'il a décidé, prouvé et touché, et les suivants s'en servent.

### Pourquoi celui-là et pas l'extension de gdpr-site-auditor

| Critère | Cairn (mémoire multi-agents) | gdpr-site-auditor + graphe de trackers |
|---|---|---|
| Relate et contexte connecté (30) | Colle à tout ce que Relate annonce : transactions entre agents, traversée, vecteurs, MCP, WASM. Le graphe EST le produit. | Graphe plaqué sur un outil qui marche déjà sans lui. Pas de concurrence, donc pas de transactions. |
| Fonctionnel (25) | Course d'agents reproductible, test d'invariant, persistance. | Dépend de sites externes qui changent. |
| Utilité (20) | Problème que tout le monde qui lance 2+ agents rencontre déjà : ils s'écrasent et se répètent. | Réel mais de niche (conformité RGPD). |
| Doc/repro (15) | Démo déterministe sans clé API. | Scans réseau, plus fragile. |
| Créativité (10) | Moyenne haute : « le contexte comme graphe avec provenance ». | Moyenne. |

Enzo a déjà vécu le problème en production (orchestrateur, mémoire de contexte partagée, kanban). Cairn est du code neuf, mais le README le dit : le design vient de cette expérience (le règlement autorise « new or extend »). Aucune donnée de production dans le seed.

### Pitch en 3 phrases

Quand plusieurs agents IA travaillent sur le même projet, ils se marchent dessus : deux prennent la même tâche, un troisième refait une décision déjà prise, personne ne sait pourquoi un fichier a changé. Cairn range tâches, décisions, preuves et fichiers dans un graphe Relate embarqué : les prises de tâche sont des transactions (un seul gagnant, les autres reçoivent une erreur « réessayez » et passent à la suivante), et chaque agent demande son contexte en une requête qui mêle traversée du graphe et recherche vectorielle. Tout s'expose en MCP pour Claude Code et consorts, et se visualise sans serveur dans un onglet de navigateur grâce au WASM.

### Ce que modélise le graphe

```
(:Agent   {id, name, kind})                       kind: claude-code | worker | human
(:Run     {id, goal, started_at})
(:Task    {id, title, status, priority, version})  status: todo | claimed | done | blocked
(:Decision{id, summary, rationale, ts, status, emb})   status: active | superseded
(:Evidence{id, kind, uri, excerpt, emb})          kind: test | log | url | diff
(:Artifact{path})                                 un fichier du projet

(Task)-[:PART_OF]->(Run)
(Task)-[:DEPENDS_ON]->(Task)
(Agent)-[:CLAIMED {at, lease_until}]->(Task)
(Agent)-[:MADE]->(Decision)
(Decision)-[:ABOUT]->(Task|Artifact)
(Decision)-[:SUPERSEDES]->(Decision)
(Decision)-[:CONTRADICTS {score}]->(Decision)
(Evidence)-[:SUPPORTS|REFUTES]->(Decision)
(Task)-[:TOUCHES]->(Artifact)
(Agent)-[:EDITED {rev, at}]->(Artifact)
```

### Les 3 fonctions qui portent la note

1. **Prise de tâche transactionnelle.** Un seul statement atomique :
   ```cypher
   MATCH (t:Task {id:$tid}) WHERE t.status = 'todo'
     AND NOT EXISTS { (t)-[:DEPENDS_ON]->(d:Task) WHERE d.status <> 'done' }
   MATCH (a:Agent {id:$aid})
   SET t.status = 'claimed', t.version = t.version + 1
   CREATE (a)-[:CLAIMED {at: datetime()}]->(t)
   RETURN t.id
   ```
   Zéro ligne ou erreur de conflit (code 5, `retryable`) = course perdue, l'agent réessaie sur la tâche suivante. Détection de collision par le graphe : si deux tâches `TOUCHES` le même `Artifact`, la seconde prise renvoie le nom de l'agent qui travaille déjà dessus.
2. **`get_context(task_id)`.** Traverse 2 à 3 sauts autour de la tâche (dépendances, décisions actives, preuves, fichiers), ajoute le top-K vectoriel parmi les décisions et preuves voisines, renvoie du JSON avec le chemin de provenance de chaque élément. C'est « Context, connected » littéral.
3. **Supersession et contradiction.** Une nouvelle décision proche (similarité vectorielle) d'une décision active du même voisinage crée une arête `CONTRADICTS` et lève un drapeau pour l'agent suivant.

### Mode Relate : **directory** (store Parquet par défaut), committé dans `data/cairn-store/`

Raisons à écrire dans le README :
- le WAL est fsync'd, donc la persistance survit à un `kill -9` (démonstrable en vidéo) ;
- `relate -d data/cairn-store --read-only=live` suit le WAL pendant qu'un autre processus écrit : le juge ouvre un second terminal et regarde les agents écrire en direct. Ce suivi live est annoncé pour les dossiers natifs, pas pour `.rl`, d'où le choix du dossier ;
- on exporte aussi `data/cairn.rl` via `relate clone` pour montrer le mode fichier unique, mais la référence reste le dossier.

### Architecture : un seul processus propriétaire du store

La doc de Relate dit « un graphe par store, un utilisateur ou agent par processus ». Cairn respecte ça :

```
Claude Code ──MCP/HTTP──┐
Workers Python ──HTTP───┼──> cairn serve (1 processus, Relate embarqué, 1 connexion par requête)
Viewer web ──HTTP───────┘            │
                                     └──> data/cairn-store/  (WAL + Parquet)
Terminal du juge ──> relate -d data/cairn-store --read-only=live
Navigateur ──> viewer WASM (@relate/relate-wasm) chargé depuis snapshot.json
```

Piège à éviter : ne pas lancer un serveur MCP stdio par agent, ils se disputeraient le verrou du store (exit code 5). Un daemon, tout le monde en client.

**Plan B si le binding Python n'expose pas les transactions explicites** : l'atomicité d'un statement unique (ci-dessus) suffit, et sinon `relate serve --bolt` + driver `neo4j` avec transactions explicites.

---

## 2. Arborescence

```
cairn/
├─ README.md               # template exigé, voir §5
├─ PLAN.md  SPIKE.md       # SPIKE.md = résultats de la soirée 0, utile aussi pour le retour d'expérience
├─ Makefile                # make demo | test | bench | export | web
├─ pyproject.toml          # relate-db==<version épinglée>, fastapi, uvicorn, mcp, httpx
├─ cairn/
│  ├─ graph.py             # connexion, DDL (contraintes, index vectoriel), requêtes Cypher
│  ├─ tasks.py             # claim / release / complete + collisions
│  ├─ context.py           # get_context, supersession
│  ├─ embed.py             # embedder local par hachage (déterministe, 0 téléchargement) ; fastembed en option
│  ├─ server.py            # FastAPI + outils MCP (streamable HTTP)
│  ├─ agents.py            # workers scriptés pour la démo (vrais appels DB, LLM simulé)
│  ├─ scenario.py          # scénario seed : « ajouter un rate limiter à une API »
│  └─ cli.py               # cairn serve | demo | export | bench
├─ tests/
│  ├─ test_race.py         # N threads, 1 tâche : exactement 1 gagnant, 200 courses
│  ├─ test_persist.py      # écrire, fermer, rouvrir : tout est là
│  └─ test_context.py
├─ data/
│  ├─ cairn-store/         # store committé (petit, < 5 Mo)
│  └─ cairn.rl             # même graphe en fichier unique
├─ web/                    # statique, déployé sur GitHub Pages
│  ├─ index.html  app.js   # cytoscape.js (CDN) + Relate WASM + boutons de requêtes
│  ├─ vendor/              # fichiers du paquet @relate/relate-wasm copiés (pas de build)
│  └─ snapshot.json
├─ scripts/fresh_clone.sh  # clone propre dans Docker, lance make demo, vérifie les comptes
├─ Dockerfile  .github/workflows/ci.yml   # pytest sur linux/mac/windows + déploiement Pages
└─ bench/questions.json    # 12 questions « pourquoi / qu'est-ce qui bloque » avec réponse attendue
```

---

## 3. Plan heure par heure

### Day 0 : mer 9 déc soir (18:00 à 00:00)

| Heure | Action | Sortie |
|---|---|---|
| 18:00 à 18:30 | `pip install relate-db`, `curl -sSfL https://relatedb.ai/install.sh \| bash` (ou `irm ... \| iex` sous Windows), `relate --version`. `gh repo create cairn --public`, puis `gh repo edit --add-topic relate --add-topic relate-neo4j-hackathon`. Inscription Devpost faite, projet créé en brouillon. | Repo public avec les **deux topics dès ce soir** |
| 18:30 à 20:00 | **Spike**, un test par ligne, résultats dans SPIKE.md : (1) CRUD Cypher en Python avec paramètres ; (2) `relate.connect("./store")`, écrire, quitter, rouvrir ; (3) `CREATE VECTOR INDEX` + clause `SEARCH` avec vecteurs 64 dim ; (4) 20 threads, un `connect` partagé ou une connexion par thread, 2 écritures concurrentes sur la même tâche : quelle erreur, est-elle rejouable ; (5) transaction explicite en Python ; (6) `relate -d ./store --read-only=live` pendant qu'un script écrit ; (7) paquet `@relate/relate-wasm` dans une page, `RelateDb` + une requête ; (8) `relate clone ./store ./x.rl`. | Go/no-go par fonction |
| **20:00** | **CHECKPOINT 0.** (4) et (6) fonctionnent : plan inchangé. (4) échoue : plan B (Bolt + driver). (7) échoue : viewer de secours en HTML statique via `neo4j-viz`. Noter chaque bug rencontré : le README en fera une section « ce qu'on a trouvé », que l'équipe Neo4j lira avec plaisir. | décision écrite |
| 20:00 à 21:30 | `graph.py` (DDL, contraintes d'unicité, index vectoriel) + `tasks.py` (claim atomique) + `test_race.py` | `pytest` vert, 200 courses, 0 double prise |
| 21:30 à 23:00 | `scenario.py` + `agents.py` + `cairn demo` : 4 workers scriptés se disputent 8 tâches avec dépendances, déposent décisions et preuves. | `relate -d data/cairn-store --read-only "MATCH (n) RETURN labels(n), count(*)"` affiche un graphe riche |
| 23:00 à 00:00 | CI GitHub Actions (pytest), premier README minimal, **premier push**. | **CHECKPOINT 1 (00:00)** : repo public, tests verts en CI, store committé |

### Day 1 : jeu 10 déc

| Heure | Action | Sortie |
|---|---|---|
| 09:00 à 12:00 | `server.py` : FastAPI + outils MCP `claim_task`, `release_task`, `complete_task`, `record_decision`, `attach_evidence`, `get_context`, `why(artifact)`, `whats_blocking(task)`. Chaque outil = une transaction courte. Réponses en JSON compact. | Testé avec MCP Inspector |
| 12:00 à 13:00 | Pause | |
| 13:00 à 15:30 | `context.py` : `get_context` hybride (traversée + top-K vectoriel filtré sur le voisinage), `embed.py` par hachage de mots (aucun téléchargement, aucune clé), supersession/contradiction. `test_context.py`. | JSON avec chemins de provenance |
| 15:30 à 18:00 | **Session réelle** : `claude mcp add --transport http cairn http://localhost:7800/mcp`, Claude Code prend une tâche du scénario, consulte le contexte, enregistre une décision, pendant que les workers scriptés tournent. Enregistrer l'écran (OBS) : ce sera la matière de la vidéo. Le graphe obtenu est fusionné dans le store committé. | Trace réelle dans le store + capture brute |
| 18:00 à 19:00 | Dîner | |
| 19:00 à 22:30 | `web/` : charger `snapshot.json` dans `RelateDb` (UNWIND CREATE), dessiner avec cytoscape.js, 6 boutons de requêtes prêtes (« qui travaille sur quoi », « pourquoi ce fichier », « tâches bloquées », « décisions en conflit », « chemin tâche → preuve », « contexte de T-5 ») + une zone Cypher libre. Vendoriser les fichiers WASM dans `web/vendor/`. | Page qui marche en local avec `python -m http.server` |
| 22:30 à 00:00 | `cairn export` (snapshot.json depuis le store), workflow GitHub Pages, push. | **CHECKPOINT 2 (00:00)** : URL Pages publique, requête Cypher exécutable dans le navigateur |

### Day 2 : ven 11 déc, 08:00 à 14:00

| Heure | Action | Sortie |
|---|---|---|
| 08:00 à 10:00 | **Vue live** : le viewer interroge `/graph` du daemon toutes les 1 s, les arêtes `CLAIMED` apparaissent, les courses perdues clignotent en rouge. C'est le plan fort de la vidéo. | `make demo` + navigateur ouvert = course visible |
| 10:00 à 11:30 | `make bench` : 12 questions, trois méthodes (dump de tout le contexte, vecteur seul, graphe + vecteur). Mesurer tokens envoyés et bonne réponse trouvée ou non. Un tableau de 3 lignes dans le README. Chiffres réels, sinon on n'en met pas. | tableau |
| 11:30 à 12:00 | Dockerfile + `scripts/fresh_clone.sh` | |
| **12:00** | **FEATURE FREEZE.** Plus de nouvelle fonction. Seulement corrections et doc. | |
| 12:00 à 14:00 | README complet (squelette §5), schéma mermaid, captures. | README relu une fois |

### Day 3 : ven 11 déc, 14:00 jusqu'au dépôt

| Heure | Action | Sortie |
|---|---|---|
| 14:00 à 16:00 | **Vidéo** (storyboard §4) : OBS, voix d'Enzo, 2 prises, montage simple. 1:50 maximum. Upload YouTube en « non répertoriée » (ou Vimeo). | lien vidéo |
| 16:00 à 17:30 | **Test de clone propre** : `scripts/fresh_clone.sh` dans Docker, puis machine Windows propre ou WSL, en suivant le README mot pour mot. Tout écart = correction du README ou du code. | log de test collé dans SPIKE.md |
| 17:30 à 18:30 | Vérifs finales : topics `relate` et `relate-neo4j-hackathon` visibles sur la page du repo, store committé présent dans le dernier commit, URL Pages ouverte en navigation privée, version de `relate-db` épinglée, licence MIT. Tag `v1.0`. | check-list cochée |
| 18:30 à 20:00 | Formulaire Devpost : texte, lien repo, lien vidéo, captures, section « built with : Relate ». Relire les champs obligatoires. | brouillon complet |
| **~21:00** | **SOUMETTRE.** | confirmation Devpost |
| 21:00 à 01:00 | Réserve uniquement. On ne touche plus au code sauf bug bloquant. Si Devpost permet la modification avant la deadline, une seule relecture du texte. | |

### Liste de coupes (dans cet ordre, si le retard dépasse 1 h à un checkpoint)

1. `bench` (tableau d'évaluation) : remplacé par une phrase qualitative.
2. Option `fastembed` : le hachage local suffit.
3. Détection de contradiction : on garde seulement la supersession explicite.
4. Vue live animée : on garde le viewer WASM statique + la course montrée dans le terminal.
5. Outils MCP `why` et `whats_blocking` : ils restent des requêtes Cypher prêtes dans le viewer.
6. Session Claude Code réelle : remplacée par un client MCP scripté (le README le dit franchement).

**Jamais coupé :** store persistant committé, `test_race.py`, serveur MCP avec `claim_task` et `get_context`, README, vidéo, topics du repo, clone propre testé, viewer WASM (repli : HTML exporté avec `neo4j-viz`).

---

## 4. Storyboard vidéo (1:50, texte à l'écran sobre, voix off)

| Temps | Image | Voix |
|---|---|---|
| 0:00 à 0:10 | Terminal : 5 agents, une seule tâche. Le compteur affiche « 1 gagnant, 4 conflits ». | « Cinq agents veulent la même tâche. Un seul l'obtient. Voilà pourquoi j'ai construit Cairn. » |
| 0:10 à 0:25 | Deux fenêtres d'agents qui écrasent le même fichier notes.md (image rapide, mise en scène claire). | « Aujourd'hui les agents partagent du texte. Ils se contredisent et refont ce qui est déjà décidé. » |
| 0:25 à 0:50 | `make demo`. Le viewer se remplit : agents, tâches, décisions. Les perdants clignotent en rouge puis passent à la tâche suivante. Zoom sur l'erreur `retryable`. | « Chaque prise de tâche est une transaction Relate. Le perdant reçoit une erreur rejouable et enchaîne. Zéro double prise sur 200 courses. » |
| 0:50 à 1:10 | Claude Code (capture réelle de l'après-midi) appelle `get_context`. Le JSON apparaît, avec le chemin de provenance mis en surbrillance dans le graphe. | « Claude Code se branche en MCP. Son contexte vient d'une traversée du graphe plus une recherche vectorielle, et chaque élément dit d'où il vient. » |
| 1:10 à 1:30 | `kill -9` du serveur. Relance. Deuxième terminal : `relate -d data/cairn-store --read-only "MATCH ..."` : tout est là. | « Le graphe vit dans un dossier Relate, WAL fsync. On tue le processus, rien ne se perd, et on peut l'inspecter avec le CLI. » |
| 1:30 à 1:45 | Navigateur, lien GitHub Pages. Un clic sur « pourquoi ce fichier », puis une requête Cypher tapée à la main. | « Et sans rien installer : Relate en WebAssembly, dans cet onglet. » |
| 1:45 à 1:55 | Carte finale : tableau du bench (si gardé), URL du repo, tags `relate` et `relate-neo4j-hackathon`. | « Cairn : le contexte des agents, connecté. » |

Le texte exact de la voix off sera écrit le jeudi soir pour tenir en 1:50 en lecture à voix normale (environ 230 mots).

---

## 5. Squelette du README (template exigé)

```markdown
# Cairn: a shared, transactional context graph for AI agent teams
Topics: relate, relate-neo4j-hackathon · Video: <lien> · Live viewer (no install): <URL Pages>

## Use case
Qui : toute personne qui lance 2+ agents sur un même projet. Problème : double prise de tâche,
décisions oubliées, fichiers modifiés sans raison traçable. Cairn : ... (5 lignes)

## How it uses Relate
- Mode : **directory** (Parquet + WAL) dans `data/cairn-store/`. Aussi `data/cairn.rl` (fichier unique, via `relate clone`).
  Jamais `:memory:` pour la démo.
- Pourquoi directory : persistance fsync, et suivi live `--read-only=live` depuis un second terminal.
- Ce que modélise le graphe : (schéma §1) + une phrase par type de nœud et de relation.
- Fonctionnalités Relate utilisées, une ligne chacune avec le fichier :
  transactions/conflits (`cairn/tasks.py`), traversée Cypher (`cairn/context.py`),
  index vectoriel + SEARCH (`cairn/graph.py`), MCP (`cairn/server.py`), WASM (`web/`),
  clone directory vers .rl, mode read-only.
- Ce qu'on a trouvé en route : bugs/limites rencontrés + contournement (tiré de SPIKE.md).

## Setup and run
**Option A, zéro installation :** ouvrir <URL Pages>, cliquer sur « course d'agents », taper du Cypher.
**Option B, 3 commandes :**
    git clone https://github.com/<user>/cairn && cd cairn
    pip install -e .          # installe relate-db==<version>
    make demo                 # lance le serveur, 4 agents scriptés, ouvre http://localhost:7800
**Option C :** `docker compose up`.
Pas de clé API requise. Les agents de la démo sont scriptés (vrais appels Relate, LLM simulé) ;
la session Claude Code réelle est dans la vidéo. Brancher son propre agent :
    claude mcp add --transport http cairn http://localhost:7800/mcp
Tests : `make test` (course de 200 tentatives, persistance, contexte).

## Where the persistent store lives
`data/cairn-store/` (committé). Inspecter sans lancer Cairn :
    relate -d data/cairn-store --read-only "MATCH (n) RETURN labels(n) AS type, count(*) AS n"
    relate -d data/cairn-store --read-only --mode markdown "MATCH p=(:Task)-[*1..3]-(:Decision) RETURN p LIMIT 10"
Suivre les écritures en direct : `relate -d data/cairn-store --read-only=live ...`

## Architecture
Schéma mermaid + une phrase sur le processus unique propriétaire du store.

## Results
Tableau bench (si gardé) : tokens envoyés et réponses correctes, 3 méthodes.

## Limitations
Un processus propriétaire du store (limite documentée de Relate). Agents de démo scriptés.
Embeddings par hachage en démo, remplaçables.

## License / credits
MIT. Design inspiré d'un orchestrateur multi-agents utilisé en production par l'auteur ; code neuf pour ce hackathon.
```

---

## 6. Risques et parades

| Risque | Parade |
|---|---|
| Relate est sorti il y a quelques jours : API instable, bug de concurrence | Spike du soir 0 avec plan B (Bolt) ; version `relate-db` **épinglée** ; bugs documentés dans le README |
| Le juge ne peut pas lancer le projet | Trois voies de 30 secondes : lien Pages (WASM), 3 commandes, Docker. Store committé donc `relate -d ...` marche sans rien lancer. CI sur linux, mac, windows. Clone propre testé le vendredi |
| « In-memory seul = disqualifié » | Le store dossier est committé et référencé trois fois (README, vidéo, CI qui compte les nœuds après la démo) |
| « Prompt-only = disqualifié » | Code qui tourne, `pytest` en CI, aucune étape qui dépend d'un LLM |
| Les juges pensent à une base plaquée | La démo se joue sur la course transactionnelle et le chemin de provenance ; sans le graphe il n'y a plus de produit. Le dire dans les 10 premières secondes de la vidéo |
| Conflit de verrou entre processus | Un seul daemon propriétaire ; tous les agents sont ses clients HTTP/MCP |
| Dérive de périmètre | Feature freeze vendredi 12:00, liste de coupes ci-dessus, checkpoints à 20:00, 00:00, 00:00 |
| Vidéo hors format | Chrono vérifié, ≤ 1:55, lien public ou non répertorié testé en navigation privée |
| Topic oublié | Posé ce soir à 18:30 et revérifié vendredi à 17:30 |
| Données privées | Seed entièrement inventé, aucune donnée de l'orchestrateur ni de clients |
| Retard Devpost à l'approche de la deadline | Soumission cible 21:00 Paris, soit 9 h avant la limite |

Première action maintenant : créer le repo avec les deux topics, puis lancer le spike (§3, 18:30).
