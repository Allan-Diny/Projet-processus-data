import math
from dataclasses import replace

import pandas as pd
import pytest

from projet import kpis
from projet.config import KpiSettings, load_config

SETTINGS = KpiSettings(
    min_votes=30,
    study_years=(2010, 2025),
    rawg_rating_scale=5,
    vgchartz_score_scale=10,
    close_scores_points=5,
    press_high_band=(90, 100),
    press_reference_band=(70, 80),
    players_high_band=(4.5, 5),
    players_reference_band=(3.5, 4),
    min_games_per_year=15,
    big_publisher_min_games=10,
    year_end_months=(11, 12),
    median_rank=0.5,
    quadrant_labels=(
        "Consensus positif",
        "Presse > joueurs",
        "Joueurs > presse",
        "Consensus négatif",
    ),
    publisher_labels=("Gros éditeur", "Autre éditeur"),
)


def games_table(rows: list[dict]) -> pd.DataFrame:
    """Une petite table des jeux, comme games.parquet. Seuls les champs donnés changent."""
    defaults = {
        "game_id": 1,
        "title": "Some Game",
        "platform": "PS4",
        "level": "platform",
        "publisher": "Nintendo",
        "critic_score": float("nan"),
        "shipped_m": float("nan"),
        "release_date": pd.Timestamp("2015-06-15"),
        "release_year": 2015,
        "rawg_id": 1,
        "rawg_metacritic": 80.0,
        "rawg_rating": 4.0,
        "rawg_ratings_count": 100,
    }
    return pd.DataFrame([{**defaults, **row} for row in rows])


def scored(pairs: list[tuple[float, float, float]]) -> pd.DataFrame:
    """Une table de jeux à partir de (note presse /100, note joueurs /5, ventes en millions)."""
    rows = [
        {"rawg_id": i, "rawg_metacritic": press, "rawg_rating": players, "shipped_m": sales}
        for i, (press, players, sales) in enumerate(pairs)
    ]
    return kpis.game_table(games_table(rows), SETTINGS)


def test_game_table_counts_each_rawg_game_once():
    games = games_table(
        [
            {"game_id": 1, "rawg_id": 10, "platform": "PS4"},
            {"game_id": 2, "rawg_id": 10, "platform": "XOne"},
            {"game_id": 3, "rawg_id": 10, "platform": "All", "level": "all_platforms"},
            {"game_id": 4, "rawg_id": 20, "rawg_ratings_count": 5},
            {"game_id": 5, "rawg_id": None},
            {"game_id": 6, "rawg_id": 30, "release_year": 2005},
        ]
    )
    table = kpis.game_table(games, SETTINGS)
    assert list(table["rawg_id"]) == [10]
    assert table.loc[0, "players_100"] == 80.0


def test_game_sales_prefers_the_all_platforms_total():
    games = games_table(
        [
            {"rawg_id": 1, "shipped_m": 2.0},
            {"rawg_id": 1, "shipped_m": 3.0, "platform": "XOne"},
            {"rawg_id": 1, "shipped_m": 6.0, "platform": "All", "level": "all_platforms"},
            {"rawg_id": 2, "shipped_m": 1.0},
            {"rawg_id": 2, "shipped_m": 0.5, "platform": "PC"},
        ]
    )
    sales = kpis.game_sales(games)
    assert sales[1] == 6.0
    assert sales[2] == 1.5


def test_source_coherence():
    games = games_table(
        [
            {"rawg_id": 1, "critic_score": 8.0, "rawg_metacritic": 80.0},
            {"rawg_id": 2, "critic_score": 9.0, "rawg_metacritic": 88.0},
            {"rawg_id": 3, "critic_score": 6.0, "rawg_metacritic": 70.0},
        ]
    )
    result = kpis.source_coherence(games, SETTINGS)
    assert result["spearman"] == pytest.approx(1.0)
    assert result["median_diff"] == pytest.approx(0.0)
    assert result["share_close"] == pytest.approx(2 / 3)


def test_gap_share_and_agreement():
    table = scored([(90.0, 4.0, 1.0), (70.0, 4.0, 1.0), (85.0, 4.0, 1.0)])
    assert kpis.median_critic_user_gap(table) == pytest.approx(5.0)
    assert kpis.share_press_higher(table) == pytest.approx(2 / 3)


def test_agreement_is_one_when_rankings_match():
    table = scored([(60.0, 2.0, 1.0), (70.0, 2.5, 1.0), (80.0, 3.0, 1.0), (90.0, 3.5, 1.0)])
    assert kpis.press_player_agreement(table) == pytest.approx(1.0)


def test_empty_table_gives_nan():
    table = kpis.game_table(games_table([{"rawg_ratings_count": 0}]), SETTINGS)
    assert math.isnan(kpis.median_critic_user_gap(table))
    assert math.isnan(kpis.press_player_agreement(table))


def test_sales_correlation_ignores_games_without_sales():
    table = scored([(60.0, 3.0, 1.0), (70.0, 3.0, 2.0), (80.0, 3.0, 3.0), (90.0, 3.0, None)])
    assert kpis.sales_correlation(table, "press_100") == pytest.approx(1.0)


def test_sales_lift_press_and_players():
    table = scored(
        [
            (95.0, 4.8, 8.0),
            (75.0, 3.8, 1.0),
            (78.0, 3.9, 3.0),
            (50.0, 2.0, 100.0),
        ]
    )
    assert kpis.sales_lift_press(table, SETTINGS) == pytest.approx(8.0 / 2.0)
    assert kpis.sales_lift_players(table, SETTINGS) == pytest.approx(8.0 / 2.0)


def test_quadrants_and_consensus():
    table = scored(
        [
            (90.0, 4.5, 1.0),
            (80.0, 4.0, 1.0),
            (70.0, 1.0, 1.0),
            (50.0, 3.5, 1.0),
        ]
    )
    shares = kpis.quadrant_shares(table, SETTINGS)
    assert shares.sum() == pytest.approx(1.0)
    assert shares["Consensus positif"] == pytest.approx(0.5)
    assert shares["Presse > joueurs"] == pytest.approx(0.25)
    assert shares["Joueurs > presse"] == pytest.approx(0.25)
    assert kpis.consensus_share(table, SETTINGS) == pytest.approx(0.5)


def test_consensus_sales_ratio():
    table = scored([(90.0, 4.5, 10.0), (80.0, 4.0, 2.0), (70.0, 3.5, 3.0), (50.0, 1.5, 1.0)])
    assert kpis.consensus_sales_ratio(table, SETTINGS) == pytest.approx(3.0)


def test_disagreement_sales_correlation_sign():
    table = scored([(90.0, 4.5, 9.0), (50.0, 1.5, 8.0), (85.0, 2.0, 1.0), (60.0, 4.0, 2.0)])
    assert kpis.disagreement_sales_correlation(table) < 0


def test_gap_by_year_drops_small_years():
    rows = [{"rawg_id": i, "release_year": 2012, "rawg_metacritic": 84.0} for i in range(3)]
    rows.append({"rawg_id": 9, "release_year": 2020})
    settings = replace(SETTINGS, min_games_per_year=2)
    by_year = kpis.gap_by_year(kpis.game_table(games_table(rows), settings), settings)
    assert list(by_year.index) == [2012]
    assert by_year.loc[2012, "gap"] == pytest.approx(4.0)


def test_publisher_comparison():
    rows = [{"rawg_id": i, "publisher": "EA", "shipped_m": 5.0} for i in range(3)]
    rows.append({"rawg_id": 9, "publisher": "Petit Studio", "shipped_m": 0.5})
    settings = replace(SETTINGS, big_publisher_min_games=3)
    result = kpis.publisher_comparison(kpis.game_table(games_table(rows), settings), settings)
    assert result.loc["Gros éditeur", "n"] == 3
    assert result.loc["Autre éditeur", "sales_median_m"] == 0.5


def test_year_end_share_and_sales():
    rows = [
        {"rawg_id": 1, "release_date": pd.Timestamp("2015-11-10"), "shipped_m": 4.0},
        {"rawg_id": 2, "release_date": pd.Timestamp("2015-03-10"), "shipped_m": 1.0},
        {"rawg_id": 3, "release_date": pd.Timestamp("2015-05-10"), "shipped_m": 3.0},
        {"rawg_id": 4, "release_date": pd.Timestamp("2015-12-01"), "shipped_m": 2.0},
    ]
    table = kpis.game_table(games_table(rows), SETTINGS)
    assert kpis.year_end_share(table, SETTINGS) == pytest.approx(0.5)
    assert kpis.year_end_sales_ratio(table, SETTINGS) == pytest.approx(3.0 / 2.0)


def test_settings_are_read_from_config_toml():
    assert load_config().kpis.min_votes > 0


def test_changing_a_setting_changes_the_kpi():
    games = games_table([{"rawg_id": 1, "rawg_ratings_count": 50}])
    assert len(kpis.game_table(games, SETTINGS)) == 1
    assert len(kpis.game_table(games, replace(SETTINGS, min_votes=100))) == 0


# ----------------------------------------------------------- fonctions de l'application (TP5)


def test_publisher_kinds_and_filter_table():
    rows = [
        {"rawg_id": i, "publisher": "EA", "release_year": 2012 + i, "shipped_m": 1.0}
        for i in range(3)
    ]
    rows.append({"rawg_id": 9, "publisher": "Petit Studio", "release_year": 2013})
    settings = replace(SETTINGS, big_publisher_min_games=3)
    table = kpis.game_table(games_table(rows), settings)

    assert kpis.publisher_kinds(table, settings).value_counts().to_dict() == {
        "Gros éditeur": 3,
        "Autre éditeur": 1,
    }
    in_2013 = kpis.filter_table(table, years=(2013, 2013), settings=settings)
    assert sorted(in_2013["rawg_id"]) == [1, 9]
    big_only = kpis.filter_table(table, publisher_kind="Gros éditeur", settings=settings)
    assert sorted(big_only["rawg_id"]) == [0, 1, 2]
    # The type of a publisher is decided on the whole table, before the filter on years:
    big_in_2013 = kpis.filter_table(table, (2013, 2013), "Gros éditeur", settings)
    assert big_in_2013["rawg_id"].tolist() == [1]


def test_median_sales_by_band_includes_the_upper_bound():
    table = scored(
        [(55, 3.0, 1.0), (70, 3.0, 2.0), (75, 3.0, 4.0), (95, 3.0, 9.0), (85, 3.0, None)]
    )
    result = kpis.median_sales_by_band(table, "press_100", (60, 70, 80, 90))
    assert result["band"].tolist() == ["≤ 60", "60 à 70", "70 à 80", "80 à 90", "> 90"]
    assert result["n"].tolist() == [1, 1, 1, 0, 1]  # the game without sales is not counted
    assert result["sales_median_m"].tolist()[:3] == [1.0, 2.0, 4.0]


def test_top_disagreements_says_who_prefers_the_game():
    table = scored([(95, 2.0, 1.0), (50, 4.9, 1.0), (75, 3.75, 1.0), (76, 3.8, 1.0)])
    result = kpis.top_disagreements(table, n=2)
    assert len(result) == 2
    preferred = dict(zip(result["press_100"], result["preferred_by"], strict=True))
    assert preferred == {95.0: "la presse", 50.0: "les joueurs"}
