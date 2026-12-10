# Projet processus data : jeux vidéo

Projet de l'UE Processus Data (M2 SID, Aix-Marseille Université), qui reprend notre projet de
Fouille de données. Question étudiée : **la presse et les joueurs jugent-ils les jeux de la même
façon, et la note de la presse est-elle liée au succès commercial ?**

Le projet collecte les ventes et les notes des jeux vidéo, et les nettoie avec des fonctions testées
(`src/projet/transform.py`).

Participants : Allan DINY, Wael HILAL.

## Sources de données

| Source | Contenu | Accès | Copie figée |
|---|---|---|---|
| [VGChartz](https://www.vgchartz.com/gamedb/) | Une ligne par jeu et par console : éditeur, notes presse et joueurs (sur 10), unités vendues (millions), date de sortie | Scraping (pas d'API) | `data/frozen/vgchartz.json` |
| [RAWG](https://rawg.io/apidocs) | Note presse Metacritic (sur 100), note des joueurs (sur 5), nombre de votes | API, clé gratuite | pas encore collectée |

La copie figée de VGChartz est commitée : le nettoyage et les tests fonctionnent sans réseau.
VGChartz est un site scrapé : sa copie est rafraîchie à la main, avec une pause entre les
requêtes (vérifier les conditions d'utilisation et le `robots.txt` du site avant de relancer une
collecte complète). Données RAWG : source [RAWG](https://rawg.io).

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

## Nettoyage des données

Les fonctions de nettoyage sont dans `src/projet/transform.py`. Depuis Python ou un notebook :

```python
import pandas as pd
from projet.config import load_config
from projet.transform import build_games_table, clean_vgchartz

path = load_config().data_dir / "frozen" / "vgchartz.json"
raw = pd.read_json(path, dtype=False, convert_dates=False)  # tout reste du texte, comme collecté
games = build_games_table(clean_vgchartz(raw), None)  # None : pas encore de données RAWG
```

Refaire la copie figée de VGChartz (scraping complet, environ 25 minutes) :

```bash
uv run python -m projet.ingest
```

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

Les tests n'utilisent pas le réseau.

## Organisation du projet

```
pyproject.toml, uv.lock   dépendances et versions exactes
config.toml               réglages (chemins, adresses, pages) ; aucun secret
src/projet/               le code : config, ingest, transform
tests/                    les tests (pytest)
notebooks/                exploration et figures ; importent les fonctions de src/projet
data/frozen/              copie figée de VGChartz (commitée)
```
