# Bascule de la veille quotidienne vers Janus — mode d'emploi

## En bref
Le kit v2 automatise exactement la méthode suivie à la main depuis novembre. Le modèle local n'écrit plus le rapport
entier (90 Ko, trop gros pour un contexte de 32K) : il écrit seulement **ce qui change** (le « delta »).
Un script recopie tout le reste, numérote les sources et valide. Il a été testé en rejouant à l'identique les rapports
des 14, 15 et 16 décembre.

**Recommandation :** déposer le kit, faire tourner Janus **5 jours à blanc** pendant que je continue de publier,
comparer, puis basculer.

## Pourquoi ce design
- **Fiabilité :** le modèle produit 3 à 6 Ko de JSON au lieu de 90 Ko. Les longueurs sont imposées par le schéma.
- **Aucune source inventée :** chaque fait renvoie à un article précis (lien, titre, date) retenu par le script.
  Le modèle cite seulement des numéros [F12] et n'écrit jamais d'URL.
- **Stabilité :** ce qui n'a pas changé reste identique, mot pour mot. L'animation de l'app ne s'allume donc que
  sur de vrais changements.
- **Garde-fous :** si un nom d'indicateur ou une hypothèse est mal recopié, ou si une source est inconnue, le delta
  est refusé et renvoyé au modèle (2 corrections au maximum). Sinon, **rien n'est publié**.

## Ce que contient le kit
| Fichier | Rôle |
|---|---|
| `AGENTS.md` | règles de ton agent (mises à jour pour la v2) |
| `janus/TASKS.md` | les tâches de bascule, dans l'ordre (A5 → H1 → H2 → A2 → H3) |
| `janus/fetch_sources.py` | lit les sources et découpe les fils en articles datés, avec leur lien |
| `janus/generate.py` | extraction des faits, rédaction du delta, boucle de correction, journal des jetons et durées |
| `janus/apply_delta.py` | applique le delta au rapport d'hier (déterministe) |
| `janus/delta.schema.json` | format imposé au modèle |
| `janus/prompts/extract.txt`, `delta.txt` | la méthode éditoriale (régions, canaux, diesel, hypothèses, contre-lecture…) |
| `janus/publish.py` | validation renforcée (continuité des sources et des hypothèses) et publication |
| `janus/compare.py` | compare un rapport Janus et un rapport Claude du même jour |
| `janus/tests/` | 19 tests sans LLM ni réseau, avec les rapports réels des 11 au 16 décembre |
| `janus/sources.json` | les 52 sources existantes, plus 6 nouvelles en fin de liste, à vérifier |

`run_canari.sh` et `setup_host.sh` ne changent pas.

## Étapes
1. **Toi :** dans GitHub, glisse le contenu du zip à la racine du dépôt, en un seul commit (les dossiers sont conservés).
   Si `prompts/synthesize.txt` existe, garde-le pour l'instant ; il ne sert plus.
2. **Ton agent (A5, déjà `ready`) :** il lance les tests et vérifie les sources en direct. Il te dit lesquelles tombent.
3. **Toi (H1) :** lance `setup_host.sh` sur l'hôte, puis ajoute 4 lignes de réglage (voir TASKS.md).
4. **Toi (H2) :** 5 matins en mode `NO_PUBLISH=1`. Rien n'est publié. Les fichiers restent dans `janus/out/`.
5. **Ton agent (A2), ou moi :** comparaison avec mes rapports des mêmes jours, puis verdict.
6. **Toi (H3) :** tâche cron quotidienne à 5 h 40. À partir de là, j'arrête les « update du jour ».
   Je reste disponible pour une revue hebdomadaire ou en secours.

## Risques
- **Couverture plus étroite :** Janus ne fait pas de recherche web. Il ne lit que `sources.json`, alors que mes
  mises à jour s'appuyaient sur des recherches ciblées. Les 5 jours à blanc diront ce qui manque. On ajoutera alors
  des sources (toujours en fin de liste).
- **Qualité du modèle :** un modèle local de ~27B rédige moins finement. Les garde-fous empêchent les erreurs de
  forme et les sources inventées, pas une analyse moyenne. C'est ce que la revue A2 doit juger.
- **Contexte :** l'étape delta pèse environ 50 000 caractères, ce qui tient dans 32K jetons. En cas de débordement,
  baisse `JANUS_MAX_FACTS` de 90 à 60.
- **Durée :** environ 9 appels au modèle par jour (8 domaines pour l'extraction, plus le delta). La durée réelle sera
  mesurée pendant H2 (fichier `.stats.json`).

## En cas de panne
Si un rapport échoue, rien n'est publié et l'app garde celui de la veille. Colle les 200 dernières lignes de
`janus/run.log` à ton agent (tâche A3), ou demande-moi « update du jour » en secours.
