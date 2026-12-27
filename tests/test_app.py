from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from projet import ingest, monitoring

APP = Path(__file__).resolve().parents[1] / "app" / "streamlit_app.py"
TABLE = APP.parents[1] / "data" / "processed" / "games.parquet"

pytestmark = pytest.mark.skipif(not TABLE.exists(), reason="the games table has not been built")


def test_app_starts_without_error():
    app = AppTest.from_file(str(APP), default_timeout=60).run()
    assert not app.exception
    assert app.title[0].value.startswith("Jeux vidéo")
    assert len(app.tabs) == 5


def test_app_filters_change_the_number_of_games():
    app = AppTest.from_file(str(APP), default_timeout=60).run()
    total = app.metric[0].value  # "Jeux après filtres", in the sidebar
    app.slider[0].set_value((2015, 2015)).run()
    assert not app.exception
    assert app.metric[0].value != total


RECENT = {"built_at": "2026-12-25T17:17:23+00:00"}


def set_collection(monkeypatch, reports_dir, collected_at: str, rows_collected=7141) -> None:
    """Replace the recorded collections, without touching the files of the repository."""
    monkeypatch.setattr(monitoring, "REPORTS_DIR", reports_dir)  # empty: no other alert
    entry = {
        "collected_at": collected_at,
        "rows_collected": rows_collected,
        "rows_before": 7141,
        "max_pages": None,
    }
    monkeypatch.setattr(ingest, "load_collections", lambda frozen: {"rawg": entry})
    # The table itself was just built: only the collection can turn the banner red.
    monkeypatch.setattr(
        monitoring,
        "freshness",
        lambda metadata: {**RECENT, "age_days": 0.0, "ok": True},
    )


def days_ago(days: float) -> str:
    return (datetime.now(UTC) - timedelta(days=days)).isoformat(timespec="seconds")


def test_app_without_monitoring_report_shows_a_message(monkeypatch, tmp_path):
    monkeypatch.setattr(monitoring, "REPORTS_DIR", tmp_path)
    app = AppTest.from_file(str(APP), default_timeout=60).run()
    assert not app.exception
    assert len(app.tabs) == 5
    assert any("Pas encore de rapport" in info.value for info in app.info)


def test_banner_is_green_after_a_recent_and_complete_collection(monkeypatch, tmp_path):
    set_collection(monkeypatch, tmp_path, days_ago(1))
    app = AppTest.from_file(str(APP), default_timeout=60).run()
    assert not app.exception
    assert not app.error
    assert "Table construite" in app.success[0].value


@pytest.mark.parametrize(("days", "rows"), [(9, 7141), (1, 0), (1, 40)])
def test_banner_is_red_after_an_old_or_incomplete_collection(monkeypatch, tmp_path, days, rows):
    set_collection(monkeypatch, tmp_path, days_ago(days), rows)
    app = AppTest.from_file(str(APP), default_timeout=60).run()
    assert not app.exception
    assert "Table construite" in app.error[0].value
    assert any(error.value.startswith("RAWG :") for error in app.error)  # in the Monitoring tab
