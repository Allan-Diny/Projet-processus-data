# Projet processus data : jeux vidéo

![tests](https://github.com/Allan-Diny/Projet-processus-data/actions/workflows/tests.yml/badge.svg)

Projet de l'UE Processus Data (M2 SID, Aix-Marseille Université), qui reprend notre projet de
Fouille de données. Question étudiée : **la presse et les joueurs jugent-ils les jeux de la même
façon, et la note de la presse est-elle liée au succès commercial ?**

Le projet collecte les ventes et les notes des jeux vidéo, les nettoie, les valide, produit une
table (`data/processed/games.parquet`) et des indicateurs testés, présentés dans une application
web (Streamlit).

Participants : Allan DINY, Wael HILAL.

## Sources de données

| Source | Contenu | Accès | Copie figée |
|---|---|---|---|
| [VGChartz](https://www.vgchartz.com/gamedb/) | Une ligne par jeu et par console : éditeur, notes presse et joueurs (sur 10), unités vendues (millions), date de sortie | Scraping (pas d'API) | `data/frozen/vgchartz.json` |
| [RAWG](https://rawg.io/apidocs) | Note presse Metacritic (sur 100), note des joueurs (sur 5), nombre de votes | API, clé gratuite | `data/frozen/rawg.json` (créée par le premier rafraîchissement) |

Les copies figées sont commitées : tout le projet fonctionne sans réseau à partir d'elles.
VGChartz est un site scrapé : il n'est **pas** scrapé automatiquement. Sa copie est rafraîchie à la
main, avec une pause entre les requêtes (vérifier les conditions d'utilisation et le `robots.txt`
du site avant de relancer une collecte complète). Données RAWG : source [RAWG](https://rawg.io).

## Installation

Avec uv :

```bash
uv sync
```

Avec conda (Python 3.12) :

```bash
conda activate mlops
pip install -e . --group dev
```

Avec conda, enlever le préfixe `uv run` de toutes les commandes ci-dessous.

## Pipeline

```
ingest   ->   validate    ->   transform     ->     validate   ->    save
```

Une seule commande construit toute la table `data/processed/games.parquet` :

```bash
uv run python -m projet.pipeline                       # depuis les copies figées, sans réseau
uv run python -m projet.pipeline --source live --max-pages 5   # collecte en direct (clé RAWG nécessaire)
```

Rafraîchir une copie figée (les nouvelles lignes remplacent les anciennes, les autres sont gardées) :

```bash
uv run python -m projet.ingest vgchartz                # scraping complet, environ 25 minutes
uv run python -m projet.ingest vgchartz --max-pages 5  # seulement les 5 premières pages
uv run --env-file .env python -m projet.ingest rawg    # clé RAWG nécessaire
```

Le pipeline peut être relancé sans risque autant de fois qu'on veut : un jeu déjà présent dans la
table est remplacé par sa nouvelle version, jamais dupliqué. Si les données ne respectent pas le
schéma, la commande s'arrête avec le code 1 et rien n'est enregistré.

Chaque collecte (`projet.ingest`) écrit dans `data/frozen/collections.json` sa date et le nombre de
lignes trouvées avant la fusion, et garde la copie qu'elle remplace (`rawg_previous.json` ou
`vgchartz_previous.json`). Le [monitoring](#monitoring) s'appuie sur ces fichiers.

À côté de la table, le pipeline écrit `data/processed/metadata.json` : date de construction,
dernière mise à jour VGChartz, nombre de jeux RAWG et de lignes reliées. L'application s'en sert
pour son bandeau de fraîcheur.

### Règles de nettoyage

- `N/A`, chaîne vide et `Unknown` deviennent des valeurs manquantes ; les notes et les ventes
  (`1.80m`) deviennent des nombres.
- Les dates (`25th Oct 04`) sont lues avec une année sur deux chiffres : 00-68 = 20xx, 69-99 = 19xx.
  Beaucoup de dates au 1er janvier ne donnent en réalité que l'année.
- Les lignes `Series` sont supprimées : ce sont les totaux d'une franchise entière (Tetris :
  520 millions), pas des jeux.
- Les lignes `All` sont gardées avec `level = all_platforms` : ce sont les totaux d'un jeu sur toutes
  ses consoles, qui ont aussi leurs propres lignes.
- Un même jeu listé deux fois pour la même console : la ligne la mieux classée est gardée.
- Jointure avec RAWG par titre normalisé (minuscules, sans accents ni ponctuation) : toutes les
  consoles d'un jeu reçoivent la même entrée RAWG. Limite : deux jeux différents de même titre
  (un remake, par exemple) peuvent être confondus.

### Colonnes de la table

| Colonne | Signification |
|---|---|
| `game_id` | Identifiant VGChartz (unique) |
| `rank` | Position dans le classement VGChartz |
| `title`, `title_key` | Titre, et titre normalisé utilisé pour la jointure |
| `platform` | Console (`All` pour les totaux toutes consoles) |
| `level` | `platform` (un jeu sur une console) ou `all_platforms` (total) |
| `publisher` | Éditeur |
| `vgchartz_score`, `critic_score`, `user_score` | Notes VGChartz, presse et joueurs, sur 10 |
| `shipped_m` | Unités vendues (expédiées), en millions |
| `release_date`, `release_year` | Date et année de sortie |
| `rawg_id` | Identifiant RAWG du jeu correspondant |
| `rawg_metacritic` | Note presse Metacritic, sur 100 |
| `rawg_rating`, `rawg_ratings_count` | Note des joueurs RAWG (sur 5) et nombre de votes |

## Vérifications

```bash
uv run ruff check
uv run ruff format --check
uv run pytest
```

Les tests n'utilisent jamais le réseau : les appels sont remplacés par des réponses préparées, et
le scraping est testé sur un petit morceau de HTML.

## Automatisation

| Workflow | Quand | Ce qu'il fait |
|---|---|---|
| `tests` (`tests.yml`) | À chaque push et à chaque pull request | `uv sync --locked`, `ruff check`, `ruff format --check`, `pytest` |
| `refresh data` (`refresh.yml`) | Chaque lundi à 05:17 UTC, ou à la main (bouton **Run workflow**) | Rafraîchit `data/frozen/rawg.json` depuis l'API, reconstruit la table, contrôle les données ([monitoring](#monitoring)), garde la page complète 14 jours (artefact `monitoring-report`), et commite les données et le résumé du monitoring |

Les résultats sont visibles dans l'onglet **Actions** de GitHub, et dans le badge en haut de ce
README. Les commits `Refresh data AAAA-MM-JJ` de `github-actions[bot]` sont les rafraîchissements.
Faire `git pull` au début de chaque séance de travail.

Les contrôles du monitoring ne sont pas dans `tests` : des données anciennes bloqueraient les pull
requests, même celles qui ne touchent pas aux données.

## Clés d'API

La clé RAWG n'est jamais écrite dans un fichier suivi par Git.

- **En local** : dans un fichier `.env` à la racine (déjà dans `.gitignore`) :
  `RAWG_API_KEY=...`, puis `uv run --env-file .env python ...` (conda : `python-dotenv`).
- **Sur GitHub** : *Settings → Secrets and variables → Actions → New repository secret*, nom
  `RAWG_API_KEY`. Le workflow `refresh data` la reçoit comme variable d'environnement.


## Indicateurs (KPI)

Les indicateurs sont définis dans `src/projet/kpis.py` : chaque KPI est une fonction, couverte par
un test dans `tests/test_kpis.py`. Les seuils sont des constantes nommées en haut du fichier.

### Liste des indicateurs

| KPI (fonction) | Définition | Unité | Exclusions particulières |
|---|---|---|---|
| `source_coherence` | Accord entre la note presse VGChartz (×10) et le Metascore RAWG : corrélation de Spearman, écart médian, part des jeux à moins de 5 points | Spearman (−1 à 1), points, part (0 à 1) | Jeux sans les deux notes ; sans filtre de votes ni de période |
| `median_critic_user_gap` | Écart médian presse − joueurs | points sur 100 | — |
| `share_press_higher` | Part des jeux que la presse note strictement plus haut que les joueurs | part (0 à 1) | — |
| `press_player_agreement` | Corrélation de Spearman entre note presse et note joueurs | −1 à 1 | — |
| `sales_correlation` | Corrélation de Spearman entre les ventes et une autre colonne (note presse, note joueurs, nombre de votes) | −1 à 1 | Jeux sans ventes |
| `sales_lift_press` | Ventes médianes des jeux notés plus de 90 par la presse / celles des jeux notés entre 70 (exclu) et 80 | ratio | Jeux sans ventes |
| `sales_lift_players` | Ventes médianes des jeux notés plus de 4,5/5 par les joueurs / celles des jeux entre 3,5 (exclu) et 4 | ratio | Jeux sans ventes |
| `quadrant_shares` | Part des jeux dans chaque quadrant : au-dessus (rang ≥ 0,5) ou en dessous de la médiane chez la presse et chez les joueurs | part (0 à 1), total = 1 | — |
| `consensus_share` | Part des jeux en consensus positif ou négatif | part (0 à 1) | — |
| `consensus_sales_ratio` | Ventes médianes du consensus positif / celles du consensus négatif | ratio | Jeux sans ventes |
| `disagreement_sales_correlation` | Corrélation de Spearman entre l'intensité du désaccord (\|écart en percentiles\|) et les ventes | −1 à 1 | Jeux sans ventes |
| `gap_by_year` | Par année de sortie : nombre de jeux, notes médianes, écart médian | jeux, points sur 100 | Années avec moins de 15 jeux (`MIN_GAMES_PER_YEAR`) |
| `publisher_comparison` | Gros éditeurs (au moins 10 jeux dans la table) contre les autres : nombre de jeux, ventes médianes, note presse médiane, écart médian | jeux, millions, points | Jeux sans éditeur |
| `year_end_share` | Part des jeux sortis en novembre ou décembre | part (0 à 1) | Jeux sans date de sortie |
| `year_end_sales_ratio` | Ventes médianes des sorties de novembre-décembre / celles du reste de l'année | ratio | Jeux sans date ou sans ventes |

## Application

```bash
uv run streamlit run app/streamlit_app.py      # conda : streamlit run app/streamlit_app.py
```

Le navigateur ouvre http://localhost:8501 (arrêt : Ctrl+C dans le terminal). Cinq onglets :

- **Indicateurs** : les KPIs presse / joueurs et notes / ventes, avec leur définition ;
- **Presse contre joueurs** : nuage de points des deux notes, part des consensus et désaccords,
  écart selon l'année de sortie, les plus grands désaccords ;
- **Ventes** : ventes médianes par tranche de note presse et de note joueurs, gros éditeurs contre
  les autres, sorties de fin d'année ;
- **Données** : taille de la table, cohérence entre VGChartz et RAWG, limites ;
- **Monitoring** : âge et lignes de la dernière collecte par source, alertes, valeurs manquantes
  avec leur seuil, dérive.

Filtres (barre de gauche) : années de sortie et type d'éditeur. Un bandeau en haut indique la date
de construction de la table et celle de la dernière collecte RAWG. Il devient rouge si l'une des deux
dépasse 8 jours, ce qui signale un rafraîchissement hebdomadaire de RAWG en panne, ou si la dernière
collecte RAWG est vide ou incomplète.

L'application ne collecte jamais de données : elle lit seulement des fichiers commités
(`data/processed/games.parquet` et `metadata.json`, `data/frozen/collections.json`,
`reports/monitoring.json`), donc elle démarre depuis un simple clone du dépôt. Tous ses calculs
sont des fonctions de `src/projet` (`kpis.py`, `monitoring.py`), testées ; le test
`tests/test_app.py` vérifie qu'elle démarre et que les filtres fonctionnent.

## Monitoring

Une panne de données ne provoque pas d'erreur : l'application s'affiche, mais avec des chiffres
anciens ou faux. Le module `src/projet/monitoring.py` cherche ces pannes silencieuses.

```bash
uv run python -m projet.monitoring            # écrit reports/monitoring.json et monitoring.html
uv run python -m projet.monitoring --check    # pareil, et code 1 si un contrôle bloquant échoue
```

`monitoring.json` est le résumé commité, lu par l'onglet Monitoring de l'application.
`monitoring.html` est la page complète d'Evidently pour RAWG (`monitoring_vgchartz.html` pour
VGChartz, après une nouvelle collecte) : trop grosse pour être commitée, elle est dans l'artefact
`monitoring-report` du workflow. Sans collecte précédente, elle décrit seulement les données.

### Ce qui est surveillé, et à partir de quel seuil

| Contrôle | Seuil d'alerte | Justification | Workflow |
|---|---|---|---|
| Âge de la dernière collecte RAWG | Plus de 8 jours, ou date inconnue | Collecte hebdomadaire, plus un jour de marge | **Échec** |
| Âge de la dernière collecte VGChartz | Plus de 180 jours, ou date inconnue | Collecte manuelle ; choix de projet, pas une mesure | Avertissement |
| Lignes collectées, toutes sources | 0 ligne | Un scraper ou une API qui ne renvoie rien, sans erreur | **Échec** |
| Lignes collectées par RAWG / lignes de la copie avant fusion | Moins de 90 % | 10 % de 7 141 jeux font environ 18 pages de l'API : quelques jeux retirés passent, pas un arrêt en cours de collecte | **Échec** |
| Même rapport pour VGChartz | Moins de 90 % | Même raison | Avertissement |
| Valeurs manquantes, par colonne | Tableau suivant | Une colonne qui se vide : page ou API modifiée, jointure cassée | **Échec** |
| Dérive des distributions entre les deux dernières collectes | Distance de plus de 0,1 | Voir « Dérive » | Signalée |
| Nombre de lignes de la copie entre les deux dernières collectes | Variation de plus de 10 % | Même tolérance que les lignes collectées | Signalée |

Les lignes sont comptées **avant** la fusion : la copie figée garde les anciennes lignes, donc sa
taille ne montre jamais une collecte ratée. Une collecte limitée avec `--max-pages` est partielle
par choix : son nombre de lignes n'est pas jugé, sauf s'il est nul. L'âge est celui de la
**collecte**, pas de la table, que le pipeline peut reconstruire aujourd'hui avec de vieilles données.

Les doublons et les valeurs hors bornes sont déjà bloqués par les schémas Pandera du pipeline
(`src/projet/validate.py`), exécutés dans le même workflow : ils ne sont pas contrôlés deux fois.

Part maximale de valeurs manquantes (mesures sur les données du 25 décembre 2026) :

| Table | Colonne | Mesure | Seuil |
|---|---|---|---|
| `games` | `game_id`, `rank`, `title`, `title_key`, `platform`, `level` | 0 % | 0 % |
| `games` | `publisher` | 17,2 % | 22 % |
| `games` | `release_date`, `release_year` | 14,1 % | 19 % |
| `games` | `critic_score` | 89,9 % | 95 % |
| `games` | `shipped_m` | 93,7 % | 97 % |
| `games` | `vgchartz_score` | 96,2 % | 98 % |
| `games` | `user_score` | 99,4 % | 99,7 % |
| `games` | `rawg_id`, `rawg_metacritic`, `rawg_ratings_count` | 79,9 % | 85 % |
| `games` | `rawg_rating` | 80,3 % | 85 % |
| RAWG brut | `metacritic`, `ratings_count` | 0 % | 5 % |
| RAWG brut | `released` | 0,2 % | 5 % |
| RAWG brut | `rating` (une note sans aucun vote est manquante) | 3,5 % | 8,5 % |

Certaines colonnes sont normalement très vides : un seuil unique n'aurait pas de sens. La règle est
la mesure plus 5 points environ. Pour `shipped_m`, `vgchartz_score` et `user_score`, presque vides,
5 points de plus effaceraient presque toutes les valeurs : le seuil correspond à la perte d'environ
la moitié des valeurs connues. Les seuils sont écrits dans le code : recalculés à chaque exécution,
ils ne déclencheraient jamais.

### Dérive

Evidently compare la copie figée actuelle à celle d'avant la dernière collecte : `metacritic`,
`rating`, `ratings_count` et année de sortie pour RAWG ; notes, ventes et console pour VGChartz. La
méthode est fixée : distance de Wasserstein (divisée par l'écart-type) pour les nombres, distance de
Jensen-Shannon pour les catégories.

Le seuil de 0,1 est celui de l'exemple du TP, vérifié sur RAWG. Les 80 jeux présents dans les copies
du 10 et du 25 décembre 2026 ont bougé d'environ 0,001 au plus. Pour le reste, des simulations sur la
copie actuelle donnent, pour la colonne qui bouge le plus :

| Changement simulé | Score |
|---|---|
| 10 % de jeux en plus, tirés au hasard | moins de 0,01 |
| 5 % de votes en plus | environ 0,02 |
| 5 % de jeux en plus, les plus récents | environ 0,08 (année de sortie) |
| 10 % de jeux en plus, les plus récents | environ 0,15 (année de sortie) |
| Note des joueurs à la mauvaise échelle pour 10 % des jeux | environ 0,16 ou plus |

Pour VGChartz, il n'existe qu'une seule copie : 0,1 reste un seuil provisoire.

La dérive ne bloque pas le workflow : un afflux de jeux récents peut dépasser 0,1 sans aucune panne,
avec un score proche de celui d'une vraie erreur. C'est un signal à examiner. Sans collecte précédente, elle est
« non disponible » ; après une collecte vide ou incomplète, « non interprétable ».

### Un run rouge

Un run rouge à l'étape « Monitor the data » veut dire que l'alerte a fonctionné : lire la ligne
`CHECK FAILED`. Si l'API était en panne, relancer le workflow plus tard. Le résumé est commité quand
même, et les données aussi si le pipeline les a acceptées : la fusion garde les anciennes lignes.

**Qui est prévenu.** GitHub envoie un e-mail, selon les réglages de notification de chacun : pour un
run planifié, à la dernière personne qui a modifié le `cron` de `refresh.yml` ; pour un run manuel, à
celle qui l'a lancé. L'autre membre du groupe n'est pas prévenu automatiquement : la personne qui
reçoit l'e-mail doit lui transmettre l'alerte.

Limite : un workflow qui ne démarre plus n'envoie aucune alerte. Seul le bandeau de l'application,
dont l'âge est calculé à l'affichage, le montre.

### Point de départ

Les collectes faites avant ce module n'ont pas été comptées. Leur date dans `collections.json` est
celle du commit de la copie (25 décembre 2026 pour RAWG, 7 décembre 2026 pour VGChartz), et leur
nombre de lignes est « non mesuré ». Les lignes collectées et la dérive seront mesurées à partir de
la prochaine collecte de chaque source.

### Ce qui n'est pas surveillé

Le projet est de type **KPI / EDA** : il calcule des indicateurs, et aucun modèle n'est en service. Le
K-means et la classification hiérarchique du notebook sont exploratoires, absents du pipeline et de
l'application. La **performance** et la **surveillance d'un modèle** (précision, rappel, taille des
groupes) ne s'appliquent donc pas.

## Organisation du projet

```
pyproject.toml, uv.lock   dépendances et versions exactes
config.toml               réglages (chemins, adresses, pages) ; aucun secret
src/projet/               le code : config, ingest, validate, transform, pipeline, kpis, monitoring
app/                      l'application Streamlit
.streamlit/config.toml    couleurs et polices de l'application
tests/                    les tests (pytest)
notebooks/                exploration et figures ; importent les fonctions de src/projet
data/frozen/              copies figées, copies précédentes et dates de collecte (commitées)
data/processed/           sorties du pipeline ; seules games.parquet et metadata.json sont commitées
reports/                  monitoring.json (commité) et pages Evidently (non commitées)
.github/workflows/        tests.yml (chaque push), refresh.yml (chaque lundi)
```

Travail en équipe : chaque modification passe par une branche et une pull request, fusionnée
seulement quand le check `tests` est vert.
