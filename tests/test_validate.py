import pandas as pd
import pandera.errors
import pytest
from conftest import raw_vgchartz

from projet.transform import build_games_table, clean_vgchartz
from projet.validate import validate_games, validate_vgchartz


def games_table() -> pd.DataFrame:
    """A small correct games table, built the same way as the real one."""
    raw = raw_vgchartz(
        [
            {"Pos": "1", "Game ID": "1", "Game": "Wii Sports", "Total Shipped": "82.90m"},
            {"Pos": "2", "Game ID": "2", "Game": "Zelda", "Critic Score": "9.5"},
        ]
    )
    return build_games_table(clean_vgchartz(raw), None)


def test_validate_games_accepts_a_correct_table():
    assert len(validate_games(games_table())) == 2


def test_validate_games_refuses_a_franchise_row():
    games = games_table()
    games.loc[0, "platform"] = "Series"  # a franchise total that escaped the cleaning
    with pytest.raises(pandera.errors.SchemaErrors):
        validate_games(games)


def test_validate_games_refuses_a_date_in_the_wrong_century():
    games = games_table()
    games["release_year"] = pd.array([1975, 2075], dtype="Int64")
    with pytest.raises(pandera.errors.SchemaErrors):
        validate_games(games)


def test_validate_games_refuses_the_same_game_twice_on_one_platform():
    games = games_table()
    games.loc[1, "title_key"] = games.loc[0, "title_key"]
    with pytest.raises(pandera.errors.SchemaErrors):
        validate_games(games)


def test_validate_vgchartz_refuses_a_sales_figure_in_an_unknown_format():
    raw = raw_vgchartz([{"Total Shipped": "1,80 M"}])
    with pytest.raises(pandera.errors.SchemaErrors):
        validate_vgchartz(raw)
