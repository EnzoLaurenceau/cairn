# Ce que Cairn a coûté à construire

Relevé du 10/12/2026, sur les 4 sessions Claude Code qui ont construit Cairn les 9 et 10/12.
Chaque chiffre dit d'où il vient : **mesuré** (lu dans le journal de session) ou **estimé** (calculé avec une hypothèse écrite à côté).

## En bref

- **Temps machine** : 1 h 22 min au total.
- **Tokens** : 16,9 millions, dont 96 % relus depuis le cache.
- **Prix si c'était facturé à l'API** : 4,76 €. Tu ne l'as pas payé : tout tourne sur ton abonnement Claude.
- **Électricité de ton PC** : entre 0,01 € et 0,06 €.
- **Le plus gros gaspillage** : 41 min passées à attendre des commandes, surtout la suite de tests (2 min 11 à chaque passage).

## 1. Le temps

| Session | Ce qu'elle a fait | Durée totale | Modèle qui réfléchit | Outils qui tournent | Ni l'un ni l'autre |
|---|---|---|---|---|---|
| Plan (1) | Plan de bataille | 5 min 22 | 11 s | 4 min 52 | 19 s |
| Plan (2) | Même plan, relancé | 6 min 50 | 3 min 01 | 3 min 22 | 28 s |
| BUILD-0 | Cœur : graphe, prise de tâche, tests | 12 min 30 | 3 min 17 | 6 min 33 | 2 min 40 |
| BUILD-1 | Serveur MCP, viewer, preuves | 57 min 33 | 6 min 05 | 39 min 16 | 12 min 12 |
| **Total** | | **1 h 22 min** | **12 min 33** | **54 min 03** | **15 min 39** |

Source : **mesuré**, journal de chaque session (`05_STATE/ledger/runs/cc-<id>/metrics.json` dans la Forge).

Ce que ça veut dire :
- Le modèle ne réfléchit que 15 % du temps.
- Les outils (commandes, lectures, écritures) prennent les deux tiers du temps.
- « Ni l'un ni l'autre » est le temps mort : l'écart entre deux étapes, sans réflexion ni commande en cours.

## 2. Les tokens

Un token est un morceau de mot. Le modèle facture et consomme de l'énergie au token.

| Type | Nombre | Ce que c'est |
|---|---|---|
| Relus depuis le cache | 16 291 502 | Le contexte déjà envoyé, relu à prix réduit (10 % du prix normal) |
| Écrits dans le cache | 479 600 | Le contexte envoyé pour la première fois |
| Écrits par le modèle | 167 668 | Code, réponses et raisonnement |
| dont raisonnement | 62 565 | La réflexion avant de répondre |
| Entrée hors cache | 226 | Presque rien : le cache a tout pris |
| **Total** | **16 938 996** | |

Source : **mesuré**. 113 requêtes au modèle, toutes sur Claude Sonnet 5.5.

## 3. L'argent

| Poste | Montant | Source |
|---|---|---|
| Équivalent API, cache d'une heure | 4,76 € | **estimé** au tarif public Anthropic |
| Équivalent API, cache de 5 minutes | 4,10 € | **estimé**, même calcul |
| Facture réelle Claude | 0 € de plus | Abonnement, déjà payé chaque mois |
| Électricité du PC | 0,01 € à 0,06 € | **estimé**, voir section 4 |

L'équivalent API est ce que tu paierais sans abonnement. C'est la bonne règle pour comparer deux projets entre eux.

## 4. L'énergie

### Ton PC

Ton matériel, lu sur la machine :
- Processeur Intel Core i5-12600K (10 cœurs).
- Carte graphique AMD Radeon RX 6600 XT, plus la puce graphique Intel UHD 770.
- 24 Go de mémoire.

Pendant ces sessions, le calcul lourd se fait chez Anthropic. Ton PC fait surtout tourner les tests et le navigateur. Sa puissance est **estimée**, car le capteur de la Forge (`forge_meter`) ne tournait pas : 0 % des sessions sont couvertes par une vraie mesure.

| Hypothèse | Puissance | Énergie sur 1 h 22 | Coût à 0,142 €/kWh | Coût à 0,35 €/kWh |
|---|---|---|---|---|
| Basse : PC presque au repos | 65 W | 89 Wh | 0,013 € | 0,031 € |
| Valeur de la Forge | 93 W | 128 Wh | 0,018 € | 0,045 € |
| Haute : tests qui chargent le processeur | 130 W | 178 Wh | 0,025 € | 0,062 € |

Le prix de 0,142 €/kWh est celui que la Forge utilise. Il semble bas pour un foyer belge. 0,35 €/kWh est plus proche d'un contrat 2025, mais seul le tien fait foi.

### Les serveurs d'Anthropic

Anthropic ne publie aucune mesure d'énergie par token. La Forge l'encadre avec 3 scénarios publics.

| | Bas | Milieu | Haut |
|---|---|---|---|
| Énergie de calcul | 154 Wh | 1 197 Wh | 1 718 Wh |
| CO2 (PC + calcul) | 35 g | 342 g | 745 g |
| Eau (PC + calcul) | | 1,45 L | |

Source : **estimé**, confiance basse. Facteurs et sources dans `00_CORE/forge_agents/sustainability_factors.json` de la Forge.

## 5. Ce qui a été mal optimisé

1. **Les tests sont lents.** La suite complète prend 2 min 11. Pytest a été lancé 18 fois sur les deux sessions de build (parfois sur un seul fichier), et le script de preuve 18 fois dans BUILD-1. Dans BUILD-1, les commandes ont pris 34 min 46 sur 57 min. Parade : une suite rapide pour itérer (sans la course à 10 000 tirages), la complète seulement avant un commit.
2. **Le plan a été écrit deux fois.** Les sessions Plan (1) et Plan (2) ont reçu la même consigne. Coût du doublon : 12 min et 0,77 € d'équivalent API.
3. **15 commandes sur 132 ont échoué** (11 %). Chaque échec coûte une relance et du contexte.
4. **15 min 39 de temps mort**, surtout dans BUILD-1 (12 min).

Ce qui a bien marché : le cache. 96 % des tokens ont été relus à 10 % du prix. Sans lui, le même travail coûterait environ 10 fois plus en équivalent API.

## 6. Ce qui n'est pas compté

- Ton temps à toi : lire, décider, relire. Non mesuré.
- Les agents Hermes (dossiers `.hermes-tmp.*`) et tout appel MiMo : aucun journal de coût trouvé.
- La session d'analyse du 10/12 (estimation du score, vidéos des gagnants) et la session qui prépare les plans vidéo : encore ouvertes, pas encore relevées.
- La vraie puissance du PC : il faut lancer le capteur pendant les sessions.

## 7. Pour un projet 1 000 fois plus ambitieux

Cairn donne une règle pour estimer, pas un devis.

| Pour 1 heure de machine | Valeur |
|---|---|
| Tokens | 12,4 millions |
| Équivalent API | 3,47 € |
| Électricité PC | 0,01 € à 0,05 € |

Un projet plus gros ne coûte pas forcément 1 000 fois plus. Le contexte grossit, donc chaque requête relit plus de cache. Les tests grossissent aussi, et ils sont déjà le premier poste de temps. Pour un vrai chiffre, il faut d'abord écrire ce que le projet doit faire, en lots, puis mesurer le premier lot avec le capteur allumé.

## Refaire ce relevé

Depuis la Forge (`Documents/MODELS/.claude`) :

```
python 00_CORE/tools/ledger_backfill.py
python 00_CORE/forge_agents/token_tracker.py --interactive
```

Les chiffres de chaque session sont dans `05_STATE/ledger/runs/cc-<id>/metrics.json` et `sustainability.json`.
