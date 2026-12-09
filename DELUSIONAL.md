# DELUSIONAL — mission Cairn (prompt courant, en cours d'exécution)

```
CAIRN GAGNE LE PREMIER PRIX du hackathon Relate by Neo4j (Mac Studio), pas le top 3.

Cible de preuve, chaque chiffre mesuré dans le repo :
1. get_context est >=10x plus efficace en tokens que "dump de tout le graphe", ET trouve
   au moins autant de bonnes réponses sur un benchmark de 12 questions (bench/questions.json)
   qui vit dans le repo. Baseline = le dump, mesurée par le script de bench lui-même.
   Tableau de 3 lignes (dump | vecteur seul | graphe+vecteur) : chiffres reels ou la ligne
   est retiree avec la mention 'non mesure'.
2. L'invariant de prise de tâche est PROUVÉ : 10 000 interleavings de claims randomisés
   (agents, retries, ordres mélangés), résultat EXACTEMENT 0 double prise, 0 tâche perdue,
   0 état fantôme. La propriété est un test pytest qui tourne en CI.
3. Chaque fonctionnalité Relate annoncée dans le README est démontrée par make proof :
   un script qui exécute la transaction concurrente, le SEARCH vectoriel, le live-read,
   le clone dir->.rl, et le viewer WASM. Zéro claim dans le README sans exécution associée.
4. Le chemin du juge : git clone -> make demo -> graphe vivant à l'écran en MOINS DE 3 MINUTES
   chrono, filmé tel quel pour la vidéo. Trois voies : Pages (0 install), 3 commandes, Docker.

INVARIANT DUR (jamais violé) :
- aucun test supprimé, affaibli ou sauté ; la suite ne passe jamais au rouge "pour avancer" ;
- tout ce qui est annoncé est montré live ; tout ce qui ne l'est pas est retiré du README ;
- clone frais reproductible : 3 commandes, sans clé API, store persistant inspectable ;
- les chiffres viennent des scripts du repo, jamais de la main de l'agent.

BARRE DE PREUVE + PLANCHER HONNÊTE :
- make test vert (dont la property 10k), make bench avec tableau réel, rehearsal clone-frais
  loggé (Docker + Windows) dans SPIKE.md, chrono du chemin juge.
- Si la propriété 10k ou le WASM live heurtent un mur réel (perf, CI, API), documenter la
  preuve du plafond (mesure + cause), descendre la cible AU CHIFFRE PROUVÉ, et noter la
  différence dans le README. On s'arrête avec une preuve vraie ; on ne fabrique jamais un chiffre.

TOURS : au plus 8 rounds d'amélioration sur le bench, chaque round re-mesuré par les scripts.
Rapport final : meilleur résultat réellement mesuré, et ce qui n'a PAS été vérifié.
```

## Application concrète au planning
- BUILD-0 (core) : property test portée de 200 à 10 000 interleavings (test_race.py).
- BUILD-1 (serveur + viewer) : livrer `make proof` + le viewer live en plus du périmètre prévu.
- Day 2 : le bench 12 questions devient obligatoire (plus de coupe n°1 : il EST la preuve du critère 30 pts).
- Day 3 : le rehearsal clone-frais et le chrono 3 min sont des gates de soumission, pas des options.
