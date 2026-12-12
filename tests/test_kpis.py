import math

import pandas as pd
import pytest

from projet.kpis import (
    median_critic_user_gap,
    press_player_agreement,
    rated_games,
    sales_lift_acclaimed,
    share_press_higher,
)


def games_table(rows: list[dict]) -> pd.DataFrame:
    """Une petite table des jeux. Seuls les champs donnés changent."""
    defaults = {
        "game_id": 1,
        "title": "Some Game",
        "platform": "PS4",
        "level": "platform",
        "critic_score": float("nan"),
        "shipped_m": float("nan"),
        "rawg_id": 1,
        "rawg_metacritic": 80.0,
        "rawg_rating": 4.0,
        "rawg_ratings_count": 100,
    }
    return pd.DataFrame([{**defaults, **row} for row in rows])


def test_rated_games_counts_each_rawg_game_once():
    games = games_table(
        [
            {"game_id": 1, "rawg_id": 10, "platform": "PS4"},
            {"game_id": 2, "rawg_id": 10, "platform": "XOne"},  # même jeu, autre console
            {"game_id": 3, "rawg_id": 10, "platform": "All", "level": "all_platforms"},
            {"game_id": 4, "rawg_id": 20, "rawg_ratings_count": 5},  # trop peu de votes
            {"game_id": 5, "rawg_id": None},  # pas trouvé dans RAWG
        ]
    )
    rated = rated_games(games)
    assert list(rated["rawg_id"]) == [10]
    assert rated.loc[0, "players_100"] == 80.0  # 4/5 -> 80/100


def test_gap_and_share():
    games = games_table(
        [
            {"rawg_id": 1, "rawg_metacritic": 90.0, "rawg_rating": 4.0},  # +10
            {"rawg_id": 2, "rawg_metacritic": 70.0, "rawg_rating": 4.0},  # -10
            {"rawg_id": 3, "rawg_metacritic": 85.0, "rawg_rating": 4.0},  # +5
        ]
    )
    rated = rated_games(games)
    assert median_critic_user_gap(rated) == pytest.approx(5.0)
    assert share_press_higher(rated) == pytest.approx(2 / 3)


def test_agreement_is_one_when_rankings_match():
    rows = [
        {"rawg_id": i, "rawg_metacritic": 60.0 + 10 * i, "rawg_rating": 2.0 + i / 2}
        for i in range(4)
    ]
    assert press_player_agreement(rated_games(games_table(rows))) == pytest.approx(1.0)


def test_sales_lift_ignores_all_platforms_rows():
    games = games_table(
        [
            {"critic_score": 9.5, "shipped_m": 8.0},
            {"critic_score": 7.5, "shipped_m": 1.0},
            {"critic_score": 7.2, "shipped_m": 3.0},
            {"critic_score": 9.5, "shipped_m": 500.0, "level": "all_platforms"},
        ]
    )
    assert sales_lift_acclaimed(games) == pytest.approx(8.0 / 2.0)  # 8 / médiane(1, 3)


def test_empty_table_gives_nan():
    rated = rated_games(games_table([{"rawg_ratings_count": 0}]))
    assert math.isnan(median_critic_user_gap(rated))
