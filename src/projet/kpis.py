"""Indicateurs clés calculés sur la table des jeux. Chaque KPI est une fonction avec un test.

Les KPI « presse / joueurs » travaillent sur une ligne par jeu RAWG (voir game_table) :
- note presse = Metascore RAWG (sur 100) ;
- note joueurs = note RAWG (sur 5) x 20, pour la mettre sur 100 ;
- ventes = unités expédiées (millions) d'après VGChartz, total toutes consoles du jeu.
"""

import numpy as np
import pandas as pd

MIN_VOTES = 30  # en dessous, la note joueurs RAWG n'est pas représentative
RAWG_RATING_TO_100 = 20  # note joueurs RAWG sur 5 -> sur 100, même échelle que Metacritic
STUDY_YEARS = (2010, 2025)  # période d'étude du notebook (années de sortie complètes)
BIG_PUBLISHER_MIN_GAMES = 10  # un « gros éditeur » a au moins 10 jeux dans la table
MIN_GAMES_PER_YEAR = 15  # une année avec moins de jeux est trop peu représentée
CLOSE_SCORES_POINTS = 5  # deux notes presse à moins de 5 points sont « proches »
YEAR_END_MONTHS = (11, 12)  # sorties de fin d'année (fêtes)
QUADRANTS = ["Consensus positif", "Presse > joueurs", "Joueurs > presse", "Consensus négatif"]


#  tables de travail


def game_sales(games: pd.DataFrame) -> pd.Series:
    """Ventes (millions) par jeu RAWG : la ligne all_platforms si elle existe, sinon la somme
    des consoles (une ligne all_platforms contient déjà toutes les consoles du jeu)."""
    df = games.dropna(subset=["rawg_id"])
    total = df[df["level"] == "all_platforms"].groupby("rawg_id")["shipped_m"].max()
    summed = df[df["level"] == "platform"].groupby("rawg_id")["shipped_m"].sum(min_count=1)
    return total.combine_first(summed).rename("sales_m")


def game_table(
    games: pd.DataFrame, min_votes: int = MIN_VOTES, years: tuple[int, int] = STUDY_YEARS
) -> pd.DataFrame:
    """Une ligne par jeu RAWG, avec une note presse et une note joueurs fiables.

    Exclus : les jeux sans correspondance RAWG, avec moins de min_votes votes, ou sortis hors
    de la période years. Toutes les consoles d'un jeu reçoivent la même entrée RAWG : on n'en
    garde qu'une, sinon un jeu sorti sur 5 consoles compterait 5 fois.
    """
    df = games[games["level"] == "platform"]
    df = df.dropna(subset=["rawg_id", "rawg_metacritic", "rawg_rating"])
    df = df[df["rawg_ratings_count"] >= min_votes]
    df = df[df["release_year"].between(*years)]
    df = df.sort_values("release_date").drop_duplicates("rawg_id").copy()

    df["press_100"] = df["rawg_metacritic"].astype(float)
    df["players_100"] = df["rawg_rating"].astype(float) * RAWG_RATING_TO_100
    df["gap"] = df["press_100"] - df["players_100"]
    df["sales_m"] = df["rawg_id"].map(game_sales(games)).astype(float)
    # rangs en percentiles : comparables même si les deux notes n'ont pas la même distribution
    df["pct_press"] = df["press_100"].rank(pct=True)
    df["pct_players"] = df["players_100"].rank(pct=True)
    df["gap_pct"] = df["pct_press"] - df["pct_players"]
    press_up, players_up = df["pct_press"] >= 0.5, df["pct_players"] >= 0.5
    df["quadrant"] = np.select(
        [press_up & players_up, press_up & ~players_up, ~press_up & players_up],
        QUADRANTS[:3],
        default=QUADRANTS[3],
    )
    return df.reset_index(drop=True)


def _spearman(a: pd.Series, b: pd.Series) -> float:
    pair = pd.concat([a, b], axis=1).dropna()
    if len(pair) < 3:
        return float("nan")
    return float(pair.iloc[:, 0].corr(pair.iloc[:, 1], method="spearman"))


def _median_ratio(high: pd.Series, reference: pd.Series) -> float:
    high, reference = high.dropna(), reference.dropna()
    if high.empty or reference.empty or reference.median() == 0:
        return float("nan")
    return float(high.median() / reference.median())


# cohérence des sources


def source_coherence(games: pd.DataFrame) -> dict[str, float]:
    """Note presse VGChartz (sur 10, x10) contre Metascore RAWG, sur les jeux notés par les deux.

    Renvoie spearman (de -1 à 1), median_diff (points sur 100, VGChartz - RAWG) et
    share_close (part des jeux à moins de CLOSE_SCORES_POINTS points). Un jeu compte une fois.
    """
    df = games[games["level"] == "platform"].dropna(subset=["critic_score", "rawg_metacritic"])
    df = df.drop_duplicates("rawg_id")
    if df.empty:
        return {"spearman": float("nan"), "median_diff": float("nan"), "share_close": float("nan")}
    vgc, rawg = df["critic_score"].astype(float) * 10, df["rawg_metacritic"].astype(float)
    diff = vgc - rawg
    return {
        "spearman": _spearman(vgc, rawg),
        "median_diff": float(diff.median()),
        "share_close": float((diff.abs() < CLOSE_SCORES_POINTS).mean()),
    }


#  presse contre joueurs


def median_critic_user_gap(table: pd.DataFrame) -> float:
    """Écart médian presse - joueurs, en points sur 100. Positif : la presse note plus haut."""
    return float(table["gap"].median()) if len(table) else float("nan")


def share_press_higher(table: pd.DataFrame) -> float:
    """Part des jeux (de 0 à 1) que la presse note strictement plus haut que les joueurs."""
    return float((table["gap"] > 0).mean()) if len(table) else float("nan")


def press_player_agreement(table: pd.DataFrame) -> float:
    """Corrélation de Spearman (de -1 à 1) entre note presse et note joueurs."""
    return _spearman(table["press_100"], table["players_100"])


# notes et ventes


def sales_correlation(table: pd.DataFrame, column: str) -> float:
    """Spearman entre les ventes et une colonne (press_100, players_100, rawg_ratings_count...).
    Les jeux sans ventes connues sont exclus."""
    return _spearman(table[column], table["sales_m"])


def sales_lift_press(table: pd.DataFrame) -> float:
    """Ventes médianes des jeux à 90+ chez la presse / celles des jeux à 70-80 (ratio)."""
    press = table["press_100"]
    return _median_ratio(
        table.loc[press > 90, "sales_m"], table.loc[(press > 70) & (press <= 80), "sales_m"]
    )


def sales_lift_players(table: pd.DataFrame) -> float:
    """Ventes médianes des jeux à 4,5+ chez les joueurs / celles des jeux à 3,5-4 (ratio)."""
    players = table["players_100"] / RAWG_RATING_TO_100
    return _median_ratio(
        table.loc[players > 4.5, "sales_m"],
        table.loc[(players > 3.5) & (players <= 4), "sales_m"],
    )


# consensus


def quadrant_shares(table: pd.DataFrame) -> pd.Series:
    """Part des jeux (de 0 à 1) dans chaque quadrant : au-dessus ou en dessous de la médiane
    chez la presse et chez les joueurs. Les quatre parts font 1."""
    counts = table["quadrant"].value_counts(normalize=True)
    return counts.reindex(QUADRANTS, fill_value=0.0)


def consensus_share(table: pd.DataFrame) -> float:
    """Part des jeux en consensus (positif ou négatif), de 0 à 1."""
    shares = quadrant_shares(table)
    return float(shares["Consensus positif"] + shares["Consensus négatif"])


def consensus_sales_ratio(table: pd.DataFrame) -> float:
    """Ventes médianes du consensus positif / celles du consensus négatif (ratio)."""
    q = table["quadrant"]
    return _median_ratio(
        table.loc[q == "Consensus positif", "sales_m"],
        table.loc[q == "Consensus négatif", "sales_m"],
    )


def disagreement_sales_correlation(table: pd.DataFrame) -> float:
    """Spearman entre l'intensité du désaccord |écart en percentiles| et les ventes."""
    return _spearman(table["gap_pct"].abs(), table["sales_m"])


# évolution


def gap_by_year(table: pd.DataFrame, min_games: int = MIN_GAMES_PER_YEAR) -> pd.DataFrame:
    """Par année de sortie : nombre de jeux, notes médianes et écart médian (points sur 100).
    Les années avec moins de min_games jeux sont exclues."""
    by_year = table.groupby("release_year").agg(
        n=("rawg_id", "size"),
        press=("press_100", "median"),
        players=("players_100", "median"),
        gap=("gap", "median"),
    )
    return by_year[by_year["n"] >= min_games]


# éditeurs


def publisher_comparison(
    table: pd.DataFrame, min_games: int = BIG_PUBLISHER_MIN_GAMES
) -> pd.DataFrame:
    """Gros éditeurs (au moins min_games jeux dans la table) contre les autres : nombre de jeux,
    ventes médianes (millions), note presse médiane et écart médian. Jeux sans éditeur exclus."""
    df = table.dropna(subset=["publisher"])
    counts = df["publisher"].value_counts()
    big = df["publisher"].isin(counts[counts >= min_games].index)
    kind = np.where(big, "Gros éditeur", "Autre éditeur")
    return df.groupby(kind).agg(
        n=("rawg_id", "size"),
        sales_median_m=("sales_m", "median"),
        press=("press_100", "median"),
        gap=("gap", "median"),
    )


# période de sortie


def year_end_share(table: pd.DataFrame) -> float:
    """Part des jeux (de 0 à 1) sortis en novembre ou décembre. Jeux sans date exacte exclus."""
    months = table["release_date"].dropna().dt.month
    return float(months.isin(YEAR_END_MONTHS).mean()) if len(months) else float("nan")


def year_end_sales_ratio(table: pd.DataFrame) -> float:
    """Ventes médianes des sorties de novembre-décembre / celles du reste de l'année (ratio)."""
    df = table.dropna(subset=["release_date"])
    year_end = df["release_date"].dt.month.isin(YEAR_END_MONTHS)
    return _median_ratio(df.loc[year_end, "sales_m"], df.loc[~year_end, "sales_m"])
