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
| `refresh data` (`refresh.yml`) | Chaque lundi à 05:17 UTC, ou à la main (bouton **Run workflow**) | Rafraîchit `data/frozen/rawg.json` depuis l'API, reconstruit la table, et commite les deux fichiers s'ils ont changé |

Les résultats sont visibles dans l'onglet **Actions** de GitHub, et dans le badge en haut de ce
README. Les commits `Refresh data AAAA-MM-JJ` de `github-actions[bot]` sont les rafraîchissements.
Faire `git pull` au début de chaque séance de travail.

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

Le navigateur ouvre http://localhost:8501 (arrêt : Ctrl+C dans le terminal). Quatre onglets :

- **Indicateurs** : les KPIs presse / joueurs et notes / ventes, avec leur définition ;
- **Presse contre joueurs** : nuage de points des deux notes, part des consensus et désaccords,
  écart selon l'année de sortie, les plus grands désaccords ;
- **Ventes** : ventes médianes par tranche de note presse et de note joueurs, gros éditeurs contre
  les autres, sorties de fin d'année ;
- **Données** : taille de la table, cohérence entre VGChartz et RAWG, limites.

Filtres (barre de gauche) : années de sortie et type d'éditeur. Un bandeau en haut indique la date
de construction de la table ; il devient rouge au-delà de 8 jours, ce qui signale un rafraîchissement
hebdomadaire de RAWG en panne.

L'application ne collecte jamais de données : elle lit seulement des fichiers commités
(`data/processed/games.parquet` et `metadata.json`), donc elle démarre depuis un simple clone du
dépôt. Tous ses calculs sont des fonctions de `src/projet` (`kpis.py`, `monitoring.py`), testées ;
le test `tests/test_app.py` vérifie qu'elle démarre et que les filtres fonctionnent.

## Organisation du projet

```
pyproject.toml, uv.lock   dépendances et versions exactes
config.toml               réglages (chemins, adresses, pages) ; aucun secret
src/projet/               le code : config, ingest, validate, transform, pipeline, kpis, monitoring
app/                      l'application Streamlit
.streamlit/config.toml    couleurs et polices de l'application
tests/                    les tests (pytest)
notebooks/                exploration et figures ; importent les fonctions de src/projet
data/frozen/              copies figées des sources (commitées)
data/processed/           sorties du pipeline ; seules games.parquet et metadata.json sont commitées
.github/workflows/        tests.yml (chaque push), refresh.yml (chaque lundi)
```

Travail en équipe : chaque modification passe par une branche et une pull request, fusionnée
seulement quand le check `tests` est vert.
