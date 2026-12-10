"""Clean each source, then join them into one table: one row per game and platform."""

import re
import unicodedata

import numpy as np
import pandas as pd

MISSING_TEXT = ["N/A", "", "Unknown"]

VGCHARTZ_RENAME = {
    "Game ID": "game_id",
    "Pos": "rank",
    "Game": "title",
    "Console": "platform",
    "Publisher": "publisher",
    "VGChartz Score": "vgchartz_score",
    "Critic Score": "critic_score",
    "User Score": "user_score",
    "Total Shipped": "shipped_m",
    "Release Date": "release_date",
}
SCORE_COLUMNS = ["vgchartz_score", "critic_score", "user_score"]

# VGChartz mixes real games with aggregated rows:
# "Series" = the total of a whole franchise (Tetris: 520 million), not a game;
# "All" = the total of one game over all its platforms, which also have their own rows.
SERIES_PLATFORM = "Series"
ALL_PLATFORMS = "All"

RAWG_COLUMNS = ["rawg_id", "rawg_metacritic", "rawg_rating", "rawg_ratings_count"]
GAMES_COLUMNS = [
    "game_id",
    "rank",
    "title",
    "title_key",
    "platform",
    "level",
    "publisher",
    *SCORE_COLUMNS,
    "shipped_m",
    "release_date",
    "release_year",
    *RAWG_COLUMNS,
]


def normalize_title(titles: pd.Series) -> pd.Series:
    """A key to match one game across sources: 'Pokémon: Red & Blue' -> 'pokemon red and blue'.

    Lower case, no accents, no apostrophes, '&' read as 'and', any other punctuation as a space.
    """

    def one(title) -> str | None:
        if not isinstance(title, str):
            return None
        text = unicodedata.normalize("NFKD", title)
        text = "".join(char for char in text if not unicodedata.combining(char)).lower()
        text = re.sub(r"['’`´]", "", text).replace("&", " and ")
        text = re.sub(r"[^a-z0-9]+", " ", text).strip()
        return text or None

    return titles.map(one)


def parse_shipped(values: pd.Series) -> pd.Series:
    """'1.80m' -> 1.8 (millions of units). '250.00k' -> 0.25. 'N/A' -> NaN."""
    pattern = r"^(?P<number>[\d.]+)\s*(?P<unit>[mk]?)$"
    parts = values.astype("string").str.strip().str.extract(pattern)
    number = pd.to_numeric(parts["number"], errors="coerce")
    return number.where(parts["unit"] != "k", number / 1000).astype(float)


def parse_release_date(values: pd.Series) -> pd.Series:
    """'25th Oct 04' -> 2004-10-25. Years 00-68 are read as 20xx, 69-99 as 19xx."""
    without_suffix = values.astype("string").str.replace(
        r"^(\d{1,2})(st|nd|rd|th)\b", r"\1", regex=True
    )
    return pd.to_datetime(without_suffix, format="%d %b %y", errors="coerce")


def clean_vgchartz(raw: pd.DataFrame) -> pd.DataFrame:
    """One row per game and platform, with numbers instead of text. Franchise rows are dropped."""
    df = raw.rename(columns=VGCHARTZ_RENAME)[list(VGCHARTZ_RENAME.values())].copy()
    df = df.mask(df.isin(MISSING_TEXT))

    df["game_id"] = pd.to_numeric(df["game_id"], errors="coerce").astype("Int64")
    df["rank"] = pd.to_numeric(df["rank"], errors="coerce").astype("Int64")
    for column in SCORE_COLUMNS:
        df[column] = pd.to_numeric(df[column], errors="coerce")
    df["shipped_m"] = parse_shipped(df["shipped_m"])
    df["release_date"] = parse_release_date(df["release_date"])
    df["release_year"] = df["release_date"].dt.year.astype("Int64")

    df = df[df["platform"] != SERIES_PLATFORM]
    df["level"] = np.where(df["platform"] == ALL_PLATFORMS, "all_platforms", "platform")
    df["title_key"] = normalize_title(df["title"])
    df = df.dropna(subset=["game_id", "title_key"])

    # The same game can be listed twice for the same platform, with two ids.
    # The better-ranked entry (it usually carries the sales figure) is kept.
    df = df.sort_values(["rank", "game_id"])
    df = df.drop_duplicates("game_id").drop_duplicates(["title_key", "platform"])
    return df.reset_index(drop=True)


def clean_rawg(raw: pd.DataFrame) -> pd.DataFrame:
    """One row per title key with the RAWG press score (0-100) and player rating (0-5)."""
    df = pd.DataFrame(
        {
            "rawg_id": pd.to_numeric(raw["id"], errors="coerce").astype("Int64"),
            "title_key": normalize_title(raw["name"]),
            "rawg_metacritic": pd.to_numeric(raw["metacritic"], errors="coerce"),
            "rawg_rating": pd.to_numeric(raw["rating"], errors="coerce"),
            "rawg_ratings_count": pd.to_numeric(raw["ratings_count"], errors="coerce"),
        }
    )
    # RAWG gives a rating of 0 to games nobody rated: that is a missing value, not a score.
    df["rawg_rating"] = df["rawg_rating"].where(df["rawg_ratings_count"] > 0)
    df = df.dropna(subset=["rawg_id", "title_key"])
    # Two RAWG games with the same title: keep the one most players rated.
    df = df.sort_values("rawg_ratings_count", ascending=False, na_position="last")
    return df.drop_duplicates("title_key").reset_index(drop=True)


def build_games_table(vgchartz: pd.DataFrame, rawg: pd.DataFrame | None) -> pd.DataFrame:
    """Join the RAWG scores onto VGChartz by title. Games without a RAWG match keep NaN."""
    if rawg is None:
        rawg = pd.DataFrame({"title_key": pd.Series(dtype="object")})
        for column in RAWG_COLUMNS:
            rawg[column] = pd.Series(dtype="Int64" if column == "rawg_id" else "float")
    games = vgchartz.merge(
        rawg[["title_key", *RAWG_COLUMNS]], on="title_key", how="left", validate="many_to_one"
    )
    return games[GAMES_COLUMNS].sort_values("game_id").reset_index(drop=True)
