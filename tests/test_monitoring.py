from datetime import UTC, datetime

import pandas as pd
from conftest import raw_vgchartz

from projet import monitoring

NOW = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)


def test_build_metadata_records_the_build_date_and_the_sources():
    raw = raw_vgchartz(
        [
            {"Game ID": "1", "Last Update": "04th Dec 26"},
            {"Game ID": "2", "Last Update": "N/A"},
        ]
    )
    games = pd.DataFrame({"rawg_id": pd.array([7, None], dtype="Int64")})

    metadata = monitoring.build_metadata(raw, None, games, now=NOW)

    assert metadata["built_at"] == "2026-12-25T12:00:00+00:00"
    assert metadata["vgchartz_last_update"] == "2026-12-04"
    assert metadata["rawg_games"] == 0
    assert metadata["rows_matched_in_rawg"] == 1


def test_metadata_round_trip(tmp_path):
    path = tmp_path / monitoring.METADATA_NAME
    monitoring.write_metadata({"built_at": "2026-12-20T05:30:00+00:00"}, path)
    assert monitoring.load_metadata(path) == {"built_at": "2026-12-20T05:30:00+00:00"}
    assert monitoring.load_metadata(tmp_path / "missing.json") is None


def test_freshness_of_a_recent_table():
    result = monitoring.freshness({"built_at": "2026-12-21T12:00:00+00:00"}, now=NOW)
    assert result["age_days"] == 4.0
    assert result["ok"]


def test_freshness_of_a_table_older_than_the_weekly_refresh():
    result = monitoring.freshness({"built_at": "2026-12-10T12:00:00+00:00"}, now=NOW)
    assert result["age_days"] == 15.0
    assert not result["ok"]


def test_freshness_without_metadata_is_not_ok():
    assert monitoring.freshness(None, now=NOW) == {"built_at": None, "age_days": None, "ok": False}
