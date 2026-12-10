"""Check the data before it is used and before it is saved."""

import pandas as pd
import pandera.pandas as pa

# VGChartz gives every value as text. "N/A" stands for a missing value.
SCORE_TEXT = r"^(N/A|\d{1,2}(\.\d)?)$"  # '8.4', '10.0', 'N/A'
SHIPPED_TEXT = r"^(N/A|\d+(\.\d+)?[mk]?)$"  # '1.80m', 'N/A'
DATE_TEXT = r"^(N/A|\d{2}(st|nd|rd|th) [A-Z][a-z]{2} \d{2})$"  # '25th Oct 04', 'N/A'

RAW_VGCHARTZ_SCHEMA = pa.DataFrameSchema(
    {
        "Pos": pa.Column(int, pa.Check.ge(1), coerce=True),
        "Game ID": pa.Column(int, unique=True, coerce=True),
        "Game": pa.Column(str, nullable=False),
        "Console": pa.Column(str, nullable=False),
        "Publisher": pa.Column(str, nullable=True),
        "VGChartz Score": pa.Column(str, pa.Check.str_matches(SCORE_TEXT)),
        "Critic Score": pa.Column(str, pa.Check.str_matches(SCORE_TEXT)),
        "User Score": pa.Column(str, pa.Check.str_matches(SCORE_TEXT)),
        "Total Shipped": pa.Column(str, pa.Check.str_matches(SHIPPED_TEXT)),
        "Release Date": pa.Column(str, pa.Check.str_matches(DATE_TEXT)),
    },
    strict=False,  # other columns (Game URL, Page, Last Update) are allowed
)

RAW_RAWG_SCHEMA = pa.DataFrameSchema(
    {
        "id": pa.Column(int, unique=True, coerce=True),
        "name": pa.Column(str, nullable=False),
        "metacritic": pa.Column(float, pa.Check.in_range(0, 100), nullable=True, coerce=True),
        "rating": pa.Column(float, pa.Check.in_range(0, 5), nullable=True, coerce=True),
        "ratings_count": pa.Column(float, pa.Check.ge(0), nullable=True, coerce=True),
    },
    strict=False,
)

GAMES_SCHEMA = pa.DataFrameSchema(
    {
        "game_id": pa.Column("Int64", unique=True, nullable=False),
        "rank": pa.Column("Int64", pa.Check.ge(1), nullable=False),
        "title": pa.Column(str, nullable=False),
        "title_key": pa.Column(str, nullable=False),
        # Franchise totals are not games: they must never reach the table.
        "platform": pa.Column(str, pa.Check.ne("Series"), nullable=False),
        "level": pa.Column(str, pa.Check.isin(["platform", "all_platforms"])),
        "publisher": pa.Column(str, nullable=True),
        "vgchartz_score": pa.Column(float, pa.Check.in_range(0, 10), nullable=True),
        "critic_score": pa.Column(float, pa.Check.in_range(0, 10), nullable=True),
        "user_score": pa.Column(float, pa.Check.in_range(0, 10), nullable=True),
        # Best-selling single game: Minecraft, about 350 million (all platforms).
        "shipped_m": pa.Column(float, pa.Check.in_range(0, 500), nullable=True),
        "release_date": pa.Column("datetime64[ns]", nullable=True),
        # Two-digit years: a wrong century would give 2075 instead of 1975.
        "release_year": pa.Column("Int64", pa.Check.in_range(1970, 2030), nullable=True),
        "rawg_id": pa.Column("Int64", nullable=True),
        "rawg_metacritic": pa.Column(float, pa.Check.in_range(0, 100), nullable=True),
        "rawg_rating": pa.Column(float, pa.Check.in_range(0, 5), nullable=True),
        "rawg_ratings_count": pa.Column(float, pa.Check.ge(0), nullable=True),
    },
    strict=True,
    checks=[
        pa.Check(lambda df: df["game_id"].is_monotonic_increasing, error="game_id sorted"),
        pa.Check(
            lambda df: ~df.duplicated(["title_key", "platform"]),
            error="one row per game and platform",
        ),
    ],
)


def validate_vgchartz(df: pd.DataFrame) -> pd.DataFrame:
    """Check the raw VGChartz data. lazy=True reports every problem, not only the first."""
    return RAW_VGCHARTZ_SCHEMA.validate(df, lazy=True)


def validate_rawg(df: pd.DataFrame) -> pd.DataFrame:
    """Check the raw RAWG data."""
    return RAW_RAWG_SCHEMA.validate(df, lazy=True)


def validate_games(df: pd.DataFrame) -> pd.DataFrame:
    """Check the final table before it is written to disk."""
    return GAMES_SCHEMA.validate(df, lazy=True)
