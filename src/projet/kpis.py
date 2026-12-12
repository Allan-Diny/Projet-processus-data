import pandas as pd

MIN_VOTES = 30  # en dessous, la note joueurs RAWG n'est pas représentative
RAWG_RATING_TO_100 = 20  # note joueurs RAWG sur 5 -> sur 100, même échelle que Metacritic
HIT_PRESS_SCORE = 9.0  # note presse VGChartz (sur 10) d'un jeu « acclamé »
REFERENCE_BAND = (7.0, 8.0)  # tranche de comparaison : jeux « corrects »


def rated_games(games: pd.DataFrame, min_votes: int = MIN_VOTES) -> pd.DataFrame:
    """Une ligne par jeu RAWG, avec une note presse et une note joueurs fiables.
    """
    df = games[games["level"] == "platform"]
    df = df.dropna(subset=["rawg_id", "rawg_metacritic", "rawg_rating"])
    df = df[df["rawg_ratings_count"] >= min_votes]
    df = df.drop_duplicates("rawg_id").copy()
    df["press_100"] = df["rawg_metacritic"].astype(float)
    df["players_100"] = df["rawg_rating"].astype(float) * RAWG_RATING_TO_100
    df["gap"] = df["press_100"] - df["players_100"]
    return df.reset_index(drop=True)


def median_critic_user_gap(rated: pd.DataFrame) -> float:
    """Écart médian presse - joueurs, en points sur 100. Positif : la presse note plus haut."""
    if rated.empty:
        return float("nan")
    return float(rated["gap"].median())


def share_press_higher(rated: pd.DataFrame) -> float:
    """Part des jeux (entre 0 et 1) que la presse note strictement plus haut que les joueurs."""
    if rated.empty:
        return float("nan")
    return float((rated["gap"] > 0).mean())


def press_player_agreement(rated: pd.DataFrame) -> float:
    """Corrélation de Spearman (entre -1 et 1) entre note presse et note joueurs."""
    if len(rated) < 3:
        return float("nan")
    return float(rated["press_100"].corr(rated["players_100"], method="spearman"))


def sales_lift_acclaimed(games: pd.DataFrame) -> float:
    """Ventes médianes des jeux acclamés (presse >= 9/10) / ventes médianes des jeux à 7-8/10.

    Une ligne = un jeu sur une console (les totaux all_platforms sont exclus pour ne pas compter
    deux fois). Exclus : les lignes sans note presse VGChartz ou sans ventes.
    """
    df = games[games["level"] == "platform"].dropna(subset=["critic_score", "shipped_m"])
    low, high = REFERENCE_BAND
    acclaimed = df.loc[df["critic_score"] >= HIT_PRESS_SCORE, "shipped_m"]
    reference = df.loc[(df["critic_score"] >= low) & (df["critic_score"] < high), "shipped_m"]
    if acclaimed.empty or reference.empty or reference.median() == 0:
        return float("nan")
    return float(acclaimed.median() / reference.median())