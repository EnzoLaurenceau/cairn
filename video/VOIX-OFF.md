# VOIX OFF — vidéo de démo Cairn (1:50 max, ~230 mots)

## À quoi sert la vidéo
La vidéo est une PIÈCE OBLIGATOIRE de la soumission Devpost ("Demo video, 1-2 minutes") :
c'est elle que le jury (8 personnes de Neo4j) regarde en premier pour classer. Le règlement
exclut les projets "prompts seulement" — une vidéo avec du vrai code qui tourne + ta voix
prouve que le projet vit. Ta voix sert aussi à : montrer qu'un humain derrière comprend
son sujet (le jury note la clarté), et garder un rythme qu'une synthè vocale n'a pas.
Tu enregistres l'audio seul (micro du PC, Audacity/OBS), je monte avec les captures d'écran.

## Déroulé à l'image (déjà prévu dans PLAN.md §4) — lit au timing indiqué

[0:00] (écran : 5 agents, une seule tâche, compteur "1 gagnant, 4 conflits")
"Cinq agents veulent la même tâche. Un seul l'obtient. Voilà pourquoi j'ai construit Cairn."

[0:10] (deux agents qui écrasent le même fichier)
"Aujourd'hui les agents partagent du texte : ils se contredisent, refont ce qui est déjà
décidé, et personne ne sait pourquoi un fichier a changé."

[0:25] (make demo, le viewer se remplit, perdants en rouge)
"Chaque prise de tâche est une transaction Relate. Le perdant reçoit une réponse conflit
et enchaîne sur la tâche suivante. Résultat mesuré : zéro double prise sur dix mille courses."

[0:50] (Claude Code appelle get_context, JSON avec provenance)
"Claude Code se branche en MCP. Son contexte vient d'une traversée du graphe plus une
recherche vectorielle, et chaque élément dit d'où il vient."

[1:10] (kill -9 du serveur, relance, second terminal qui interroge le store)
"Le graphe vit dans un dossier Relate, écriture durable. On tue le processus : rien ne se
perd, et le store s'inspecte avec la ligne de commande."

[1:30] (navigateur, GitHub Pages, requête Cypher tapée à la main)
"Et sans rien installer : Relate en WebAssembly, dans cet onglet."

[1:45] (carte finale : repo, topics, lien)
"Cairn : le contexte des agents, connecté."

## Enregistrement
- Une seule prise continue, voix normale, pas de musique. Je découpe et j'ajoute les captures.
- Si tu rates une ligne : reprends la phrase, pas besoin de tout refaire.
- Format : mp3 ou wav, déposé quelque part sur le PC (me donne le chemin).
