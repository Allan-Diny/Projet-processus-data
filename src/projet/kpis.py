"""Indicateurs clés calculés sur la table des jeux."""

import numpy as np
import pandas as pd

from projet.config import KpiSettings, load_config


def _settings(settings: KpiSettings | None) -> KpiSettings:
    return settings if settings is not None else load_config().kpis


def _in_band(values: pd.Series, band: tuple[float, float]) -> pd.Series:
    """Valeurs dans la tranche (bas, haut] : borne basse exclue, borne haute incluse."""
    low, high = band
    return (values > low) & (values <= high)


def game_sales(games: pd.DataFrame) -> pd.Series:
    """Ventes (millions) par jeu RAWG : la ligne all_platforms si elle existe, sinon la somme
    des consoles (une ligne all_platforms contient déjà toutes les consoles du jeu)."""
    df = games.dropna(subset=["rawg_id"])
    total = df[df["level"] == "all_platforms"].groupby("rawg_id")["shipped_m"].max()
    summed = df[df["level"] == "platform"].groupby("rawg_id")["shipped_m"].sum(min_count=1)
    return total.combine_first(summed).rename("sales_m")


def game_table(games: pd.DataFrame, settings: KpiSettings | None = None) -> pd.DataFrame:
    """Une ligne par jeu RAWG, avec une note presse et une note joueurs fiables."""
    settings = _settings(settings)
    df = games[games["level"] == "platform"]
    df = df.dropna(subset=["rawg_id", "rawg_metacritic", "rawg_rating"])
    df = df[df["rawg_ratings_count"] >= settings.min_votes]
    df = df[df["release_year"].between(*settings.study_years)]
    df = df.sort_values("release_date").drop_duplicates("rawg_id").copy()

    df["press_100"] = df["rawg_metacritic"].astype(float)
    df["players_100"] = df["rawg_rating"].astype(float) * (100 / settings.rawg_rating_scale)
    df["gap"] = df["press_100"] - df["players_100"]
    df["sales_m"] = df["rawg_id"].map(game_sales(games)).astype(float)
    # rangs en percentiles : comparables même si les deux notes n'ont pas la même distribution
    df["pct_press"] = df["press_100"].rank(pct=True)
    df["pct_players"] = df["players_100"].rank(pct=True)
    df["gap_pct"] = df["pct_press"] - df["pct_players"]
    press_up = df["pct_press"] >= settings.median_rank
    players_up = df["pct_players"] >= settings.median_rank
    positive, press_higher, players_higher, negative = settings.quadrant_labels
    df["quadrant"] = np.select(
        [press_up & players_up, press_up & ~players_up, ~press_up & players_up],
        [positive, press_higher, players_higher],
        default=negative,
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


def source_coherence(games: pd.DataFrame, settings: KpiSettings | None = None) -> dict[str, float]:
    """Note presse VGChartz (ramenée sur 100) contre Metascore RAWG, sur les jeux notés par les
    deux sources. Un jeu compte une fois.

    Renvoie spearman (de -1 à 1), median_diff (points sur 100, VGChartz - RAWG) et share_close
    (part des jeux à moins de settings.close_scores_points points).
    """
    settings = _settings(settings)
    df = games[games["level"] == "platform"].dropna(subset=["critic_score", "rawg_metacritic"])
    df = df.drop_duplicates("rawg_id")
    if df.empty:
        return {"spearman": float("nan"), "median_diff": float("nan"), "share_close": float("nan")}
    vgc = df["critic_score"].astype(float) * (100 / settings.vgchartz_score_scale)
    rawg = df["rawg_metacritic"].astype(float)
    diff = vgc - rawg
    return {
        "spearman": _spearman(vgc, rawg),
        "median_diff": float(diff.median()),
        "share_close": float((diff.abs() < settings.close_scores_points).mean()),
    }


def median_critic_user_gap(table: pd.DataFrame) -> float:
    """Écart médian presse - joueurs, en points sur 100. Positif : la presse note plus haut."""
    return float(table["gap"].median()) if len(table) else float("nan")


def share_press_higher(table: pd.DataFrame) -> float:
    """Part des jeux (de 0 à 1) que la presse note strictement plus haut que les joueurs."""
    return float((table["gap"] > 0).mean()) if len(table) else float("nan")


def press_player_agreement(table: pd.DataFrame) -> float:
    """Corrélation de Spearman (de -1 à 1) entre note presse et note joueurs."""
    return _spearman(table["press_100"], table["players_100"])


def sales_correlation(table: pd.DataFrame, column: str) -> float:
    """Spearman entre les ventes et une colonne (press_100, players_100, rawg_ratings_count...).
    Les jeux sans ventes connues sont exclus."""
    return _spearman(table[column], table["sales_m"])


def sales_lift_press(table: pd.DataFrame, settings: KpiSettings | None = None) -> float:
    """Ventes médianes des jeux dans settings.press_high_band / celles des jeux dans
    settings.press_reference_band (Metascore). Ratio."""
    settings = _settings(settings)
    press = table["press_100"]
    return _median_ratio(
        table.loc[_in_band(press, settings.press_high_band), "sales_m"],
        table.loc[_in_band(press, settings.press_reference_band), "sales_m"],
    )


def sales_lift_players(table: pd.DataFrame, settings: KpiSettings | None = None) -> float:
    """Ventes médianes des jeux dans settings.players_high_band / celles des jeux dans
    settings.players_reference_band (note RAWG, sur son échelle d'origine). Ratio."""
    settings = _settings(settings)
    players = table["rawg_rating"].astype(float)
    return _median_ratio(
        table.loc[_in_band(players, settings.players_high_band), "sales_m"],
        table.loc[_in_band(players, settings.players_reference_band), "sales_m"],
    )


def quadrant_shares(table: pd.DataFrame, settings: KpiSettings | None = None) -> pd.Series:
    """Part des jeux (de 0 à 1) dans chaque quadrant de settings.quadrant_labels : au-dessus ou
    en dessous de settings.median_rank chez la presse et chez les joueurs. Les parts font 1."""
    settings = _settings(settings)
    counts = table["quadrant"].value_counts(normalize=True)
    return counts.reindex(list(settings.quadrant_labels), fill_value=0.0)


def consensus_share(table: pd.DataFrame, settings: KpiSettings | None = None) -> float:
    """Part des jeux en consensus (positif ou négatif), de 0 à 1."""
    settings = _settings(settings)
    positive, _, _, negative = settings.quadrant_labels
    shares = quadrant_shares(table, settings)
    return float(shares[positive] + shares[negative])


def consensus_sales_ratio(table: pd.DataFrame, settings: KpiSettings | None = None) -> float:
    """Ventes médianes du consensus positif / celles du consensus négatif (ratio)."""
    settings = _settings(settings)
    positive, _, _, negative = settings.quadrant_labels
    q = table["quadrant"]
    return _median_ratio(
        table.loc[q == positive, "sales_m"],
        table.loc[q == negative, "sales_m"],
    )


def disagreement_sales_correlation(table: pd.DataFrame) -> float:
    """Spearman entre l'intensité du désaccord |écart en percentiles| et les ventes."""
    return _spearman(table["gap_pct"].abs(), table["sales_m"])


def gap_by_year(table: pd.DataFrame, settings: KpiSettings | None = None) -> pd.DataFrame:
    """Par année de sortie : nombre de jeux, notes médianes et écart médian (points sur 100).
    Les années avec moins de settings.min_games_per_year jeux sont exclues."""
    settings = _settings(settings)
    by_year = table.groupby("release_year").agg(
        n=("rawg_id", "size"),
        press=("press_100", "median"),
        players=("players_100", "median"),
        gap=("gap", "median"),
    )
    return by_year[by_year["n"] >= settings.min_games_per_year]


def publisher_comparison(table: pd.DataFrame, settings: KpiSettings | None = None) -> pd.DataFrame:
    """Gros éditeurs (au moins settings.big_publisher_min_games jeux dans la table) contre les
    autres : nombre de jeux, ventes médianes (millions), note presse médiane et écart médian.
    Jeux sans éditeur exclus."""
    settings = _settings(settings)
    df = table.dropna(subset=["publisher"])
    kind = publisher_kinds(df, settings)
    return df.groupby(kind).agg(
        n=("rawg_id", "size"),
        sales_median_m=("sales_m", "median"),
        press=("press_100", "median"),
        gap=("gap", "median"),
    )


def year_end_share(table: pd.DataFrame, settings: KpiSettings | None = None) -> float:
    """Part des jeux (de 0 à 1) sortis dans settings.year_end_months. Jeux sans date exclus."""
    settings = _settings(settings)
    months = table["release_date"].dropna().dt.month
    return float(months.isin(settings.year_end_months).mean()) if len(months) else float("nan")


def year_end_sales_ratio(table: pd.DataFrame, settings: KpiSettings | None = None) -> float:
    """Ventes médianes des sorties de settings.year_end_months / celles du reste de l'année."""
    settings = _settings(settings)
    df = table.dropna(subset=["release_date"])
    year_end = df["release_date"].dt.month.isin(settings.year_end_months)
    return _median_ratio(df.loc[year_end, "sales_m"], df.loc[~year_end, "sales_m"])


# ----------------------------------------------------------- pour l'application (TP5)


def publisher_kinds(table: pd.DataFrame, settings: KpiSettings | None = None) -> pd.Series:
    """Pour chaque jeu, son type d'éditeur (settings.publisher_labels) : « gros » s'il a au moins
    settings.big_publisher_min_games jeux dans la table. NaN pour les jeux sans éditeur."""
    settings = _settings(settings)
    counts = table["publisher"].value_counts()
    big = table["publisher"].isin(counts[counts >= settings.big_publisher_min_games].index)
    big_label, other_label = settings.publisher_labels
    kinds = pd.Series(np.where(big, big_label, other_label), index=table.index)
    return kinds.where(table["publisher"].notna())


def filter_table(
    table: pd.DataFrame,
    years: tuple[int, int] | None = None,
    publisher_kind: str | None = None,
    settings: KpiSettings | None = None,
) -> pd.DataFrame:
    """Les jeux de game_table sortis entre years (bornes incluses) et, si publisher_kind est donné,
    de ce type d'éditeur. Le type d'éditeur et les rangs restent ceux de la table complète."""
    settings = _settings(settings)
    keep = pd.Series(True, index=table.index)
    if years is not None:
        keep &= table["release_year"].between(*years)
    if publisher_kind is not None:
        keep &= publisher_kinds(table, settings) == publisher_kind
    return table[keep].reset_index(drop=True)


def median_sales_by_band(
    table: pd.DataFrame, column: str, edges: tuple[float, ...]
) -> pd.DataFrame:
    """Par tranche de `column` (bornes `edges`, borne haute incluse) : nombre de jeux avec des
    ventes connues et ventes médianes en millions. Colonnes : band, n, sales_median_m."""
    labels = [f"≤ {edges[0]:g}"]
    labels += [f"{low:g} à {high:g}" for low, high in zip(edges[:-1], edges[1:], strict=True)]
    labels += [f"> {edges[-1]:g}"]
    df = table.dropna(subset=[column, "sales_m"])
    band = pd.cut(df[column].astype(float), bins=[-np.inf, *edges, np.inf], labels=labels)
    result = (
        df.groupby(band, observed=False)["sales_m"]
        .agg(n="size", sales_median_m="median")
        .reset_index(names="band")
    )
    result["band"] = result["band"].astype(str)
    return result


def top_disagreements(table: pd.DataFrame, n: int = 10) -> pd.DataFrame:
    """Les n jeux où presse et joueurs sont le plus en désaccord (|écart en percentiles|), avec
    qui préfère le jeu. Colonnes : title, release_year, publisher, press_100, players_100, gap,
    sales_m, preferred_by."""
    df = table.assign(strength=table["gap_pct"].abs()).nlargest(n, "strength")
    df["preferred_by"] = np.where(df["gap_pct"] > 0, "la presse", "les joueurs")
    columns = ["title", "release_year", "publisher", "press_100", "players_100", "gap", "sales_m"]
    return df[[*columns, "preferred_by"]].reset_index(drop=True)
