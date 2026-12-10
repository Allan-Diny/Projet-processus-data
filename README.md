# Projet processus data : jeux vidéo

![tests](https://github.com/Allan-Diny/Projet-processus-data/actions/workflows/tests.yml/badge.svg)

Projet de l'UE Processus Data (M2 SID, Aix-Marseille Université), qui reprend notre projet de
Fouille de données. Question étudiée : **la presse et les joueurs jugent-ils les jeux de la même
façon, et la note de la presse est-elle liée au succès commercial ?**

Le projet collecte les ventes et les notes des jeux vidéo, les nettoie, les valide, et produit une
table (`data/processed/games.parquet`).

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

## Organisation du projet

```
pyproject.toml, uv.lock   dépendances et versions exactes
config.toml               réglages (chemins, adresses, pages) ; aucun secret
src/projet/               le code : config, ingest, validate, transform, pipeline
tests/                    les tests (pytest)
notebooks/                exploration et figures ; importent les fonctions de src/projet
data/frozen/              copies figées des sources (commitées)
data/processed/           sorties du pipeline ; seule games.parquet est commitée
.github/workflows/        tests.yml (chaque push), refresh.yml (chaque lundi)
```

Travail en équipe : chaque modification passe par une branche et une pull request, fusionnée
seulement quand le check `tests` est vert.
