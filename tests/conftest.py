import pandas as pd
import pytest
import requests


@pytest.fixture
def no_internet(monkeypatch):
    """Make every network call fail, to prove that a code path works offline."""

    def refuse(*args, **kwargs):
        raise requests.ConnectionError("no internet in this test")

    monkeypatch.setattr(requests, "get", refuse)


def raw_vgchartz(rows: list[dict]) -> pd.DataFrame:
    """A raw VGChartz table as scraped (every value is text). Only the given fields change."""
    defaults = {
        "Pos": "1",
        "Publisher": "Nintendo",
        "VGChartz Score": "N/A",
        "Critic Score": "N/A",
        "User Score": "N/A",
        "Total Shipped": "N/A",
        "Release Date": "15th Jun 05",
        "Last Update": "01st Jan 20",
        "Game": "Some Game",
        "Game URL": "https://www.vgchartz.com/game/1/some-game/",
        "Game ID": "1",
        "Console": "Wii",
        "Page": 1,
    }
    return pd.DataFrame([{**defaults, **row} for row in rows])
