import pandas as pd
import pytest
from conftest import raw_vgchartz

from projet.transform import (
    build_games_table,
    clean_rawg,
    clean_vgchartz,
    normalize_title,
    parse_release_date,
    parse_shipped,
)


def test_normalize_title_matches_spellings_of_the_same_game():
    titles = pd.Series(["Pokémon: Red & Blue", "POKEMON RED AND BLUE", "Marvel’s Spider-Man", None])
    assert normalize_title(titles).tolist() == [
        "pokemon red and blue",
        "pokemon red and blue",
        "marvels spider man",
        None,
    ]


def test_parse_shipped_reads_millions_and_missing_values():
    values = pd.Series(["1.80m", "250.00k", "N/A", None])
    result = parse_shipped(values)
    assert result[:2].tolist() == [1.8, 0.25]
    assert result[2:].isna().all()


def test_parse_release_date_reads_two_digit_years():
    dates = parse_release_date(pd.Series(["18th Oct 85", "01st Dec 21", "N/A"]))
    assert dates[0] == pd.Timestamp("1985-10-18")
    assert dates[1] == pd.Timestamp("2021-12-01")
    assert pd.isna(dates[2])


def test_clean_vgchartz_turns_text_into_numbers():
    raw = raw_vgchartz(
        [
            {
                "Critic Score": "8.4",
                "User Score": "N/A",
                "Total Shipped": "1.80m",
                "Publisher": "Unknown",
            }
        ]
    )
    row = clean_vgchartz(raw).iloc[0]
    assert row["critic_score"] == 8.4
    assert pd.isna(row["user_score"])
    assert row["shipped_m"] == 1.8
    assert pd.isna(row["publisher"])
    assert row["release_year"] == 2005


def test_clean_vgchartz_drops_franchises_and_flags_all_platform_totals():
    raw = raw_vgchartz(
        [
            {"Pos": "1", "Game ID": "10", "Game": "Tetris", "Console": "Series"},
            {"Pos": "2", "Game ID": "11", "Game": "Minecraft", "Console": "All"},
            {"Pos": "3", "Game ID": "12", "Game": "Minecraft", "Console": "PC"},
        ]
    )
    games = clean_vgchartz(raw)
    assert games["title"].tolist() == ["Minecraft", "Minecraft"]
    assert games["level"].tolist() == ["all_platforms", "platform"]


def test_clean_vgchartz_keeps_the_better_ranked_duplicate():
    raw = raw_vgchartz(
        [
            {"Pos": "24123", "Game ID": "24", "Game": "Ace Combat 5", "Console": "PS2"},
            {"Pos": "2282", "Game ID": "6932", "Game": "Ace Combat 5", "Total Shipped": "1.80m"},
        ]
    )
    raw.loc[1, "Console"] = "PS2"
    games = clean_vgchartz(raw)
    assert len(games) == 1
    assert games.loc[0, "game_id"] == 6932
    assert games.loc[0, "shipped_m"] == 1.8


def raw_rawg(rows):
    return pd.DataFrame(rows, columns=["id", "name", "metacritic", "rating", "ratings_count"])


def test_clean_rawg_treats_an_unrated_game_as_missing_and_keeps_the_most_rated_duplicate():
    raw = raw_rawg(
        [
            (1, "Doom", 85, 4.4, 3000),
            (2, "DOOM", None, 0.0, 0),  # same title, nobody rated it
            (3, "Obscure Game", 60, 0.0, 0),
        ]
    )
    rawg = clean_rawg(raw).set_index("title_key")
    assert len(rawg) == 2
    assert rawg.loc["doom", "rawg_id"] == 1
    assert pd.isna(rawg.loc["obscure game", "rawg_rating"])  # 0 means "no rating"


def test_build_games_table_matches_every_platform_of_a_game_to_one_rawg_entry():
    vgchartz = clean_vgchartz(
        raw_vgchartz(
            [
                {"Pos": "1", "Game ID": "1", "Game": "Pokémon Red", "Console": "GB"},
                {"Pos": "2", "Game ID": "2", "Game": "Pokemon Red", "Console": "3DS"},
                {"Pos": "3", "Game ID": "3", "Game": "Unknown Game", "Console": "PC"},
            ]
        )
    )
    rawg = clean_rawg(raw_rawg([(50, "POKEMON RED", 89, 4.5, 900)]))

    games = build_games_table(vgchartz, rawg)

    assert games["rawg_id"].tolist()[:2] == [50, 50]
    assert pd.isna(games.loc[2, "rawg_metacritic"])


def test_build_games_table_without_rawg_has_empty_rawg_columns():
    vgchartz = clean_vgchartz(raw_vgchartz([{}]))
    games = build_games_table(vgchartz, None)
    assert games["rawg_id"].isna().all()
    assert games["rawg_rating"].dtype == float


def test_build_games_table_refuses_a_rawg_table_with_duplicate_titles():
    vgchartz = clean_vgchartz(raw_vgchartz([{}]))
    rawg = pd.DataFrame(
        {
            "title_key": ["some game", "some game"],
            "rawg_id": pd.array([1, 2], dtype="Int64"),
            "rawg_metacritic": [80.0, 70.0],
            "rawg_rating": [4.0, 3.0],
            "rawg_ratings_count": [10.0, 5.0],
        }
    )
    with pytest.raises(pd.errors.MergeError):
        build_games_table(vgchartz, rawg)
