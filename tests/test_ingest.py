import pandas as pd
from bs4 import BeautifulSoup

from projet import ingest
from projet.config import load_config

HOME = "https://www.vgchartz.com/"


def game_row(pos: str, title: str, console_img: str) -> str:
    cells = [pos, "", f'<a href="/game/{pos}00/x/">{title}</a>', console_img, "Nintendo"]
    cells += ["N/A", "8.5", "N/A", "1.20m", "15th Jun 05", "01st Jan 20"]
    return "<tr>" + "".join(f"<td>{cell}</td>" for cell in cells) + "</tr>"


def test_parse_page_reads_game_rows_and_rejects_others():
    html = (
        '<div id="generalBody"><table>'
        "<tr><th>Pos</th></tr>"  # header row: no <td>, ignored
        + game_row("1", "Wii Sports", '<img alt="Wii" src="/images/consoles/Wii_b.png">')
        + game_row("2", "Tetris", '<img src="/images/consoles/GB_b.png">')  # no alt text
        + "<tr><td>Advertisement</td></tr>"  # wrong number of cells: rejected
        + "</table></div>"
    )
    rows, rejected = ingest.parse_page(BeautifulSoup(html, "lxml"), 7, HOME)

    assert rejected == 1
    assert [row["Game"] for row in rows] == ["Wii Sports", "Tetris"]
    assert [row["Console"] for row in rows] == ["Wii", "GB"]  # GB taken from the file name
    assert rows[0]["Game ID"] == "100"
    assert rows[0]["Game URL"] == "https://www.vgchartz.com/game/100/x/"
    assert rows[0]["Total Shipped"] == "1.20m"
    assert rows[0]["Page"] == 7


def test_save_frozen_keeps_rows_a_partial_collection_did_not_find(tmp_path):
    path = tmp_path / "vgchartz.json"
    first = pd.DataFrame({"Game ID": ["1", "2"], "Total Shipped": ["1.00m", "2.00m"]})
    ingest.save_frozen(first, path, key="Game ID")
    partial = pd.DataFrame({"Game ID": ["2"], "Total Shipped": ["2.50m"]})  # game 2 updated

    written = ingest.save_frozen(partial, path, key="Game ID")

    assert sorted(written["Game ID"].astype(str)) == ["1", "2"]
    assert written.set_index("Game ID").loc["2", "Total Shipped"] == "2.50m"
    assert len(ingest.read_raw_json(path)) == 2


def test_load_frozen_without_rawg_copy(tmp_path):
    (tmp_path / "frozen").mkdir()
    ingest.save_frozen(
        pd.DataFrame({"Game ID": ["1"]}), tmp_path / "frozen" / "vgchartz.json", "Game ID"
    )
    vgchartz, rawg = ingest.load_frozen(tmp_path)
    assert len(vgchartz) == 1
    assert rawg is None


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload
        self.status_code = 200

    def raise_for_status(self):
        pass

    def json(self):
        return self.payload


def test_fetch_rawg_follows_pages_and_keeps_the_useful_fields(monkeypatch):
    pages = {
        1: {"next": "page 2", "results": [{"id": 1, "name": "A", "rating": 4.1, "tags": [1]}]},
        2: {"next": None, "results": [{"id": 2, "name": "B"}, {"id": 1, "name": "A"}]},
    }
    calls = []

    def fake_get(url, params, timeout):
        calls.append(params)
        assert params["key"] == "secret"
        return FakeResponse(pages[params["page"]])

    monkeypatch.setattr(ingest.requests, "get", fake_get)
    df = ingest.fetch_rawg(load_config().rawg, "secret")

    assert len(calls) == 2  # stops when there is no next page
    assert calls[0]["metacritic"] == "1,100"
    assert list(df.columns) == ingest.RAWG_COLUMNS  # nested fields such as tags are dropped
    assert sorted(df["id"]) == [1, 2]  # the duplicate is removed
