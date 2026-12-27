import json
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from conftest import raw_vgchartz

from projet import ingest, monitoring, pipeline, transform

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


# ---------------------------------------------------------------- freshness of the collections


def collection(date: str = "2026-12-21T12:00:00+00:00", **fields) -> dict:
    """A recorded collection: recent and complete, unless a field is given."""
    entry = {"rows_collected": 7141, "rows_before": 7141, "max_pages": None}
    return {"collected_at": date, **entry, **fields}


def test_collection_of_4_days_is_fresh():
    result = monitoring.collection_freshness({"rawg": collection()}, "rawg", now=NOW)
    assert (result["age_days"], result["ok"], result["basis"]) == (4.0, True, "collecte")


def test_collection_of_9_days_is_stale():
    old = {"rawg": collection("2026-12-16T12:00:00+00:00")}
    result = monitoring.collection_freshness(old, "rawg", now=NOW)
    assert (result["age_days"], result["ok"]) == (9.0, False)


def test_rawg_without_recorded_collection_is_not_fresh():
    metadata = {"built_at": NOW.isoformat(), "vgchartz_last_update": "2026-12-04"}
    result = monitoring.collection_freshness({}, "rawg", metadata, now=NOW)
    assert (result["date"], result["ok"]) == (None, False)


def test_vgchartz_falls_back_to_the_last_update_and_says_so():
    metadata = {"vgchartz_last_update": "2026-12-04"}
    result = monitoring.collection_freshness({}, "vgchartz", metadata, now=NOW)
    assert (result["age_days"], result["ok"]) == (21.5, True)
    assert result["basis"] == "dernière mise à jour d'un jeu"
    assert not monitoring.collection_freshness({}, "vgchartz", None, now=NOW)["ok"]


# ---------------------------------------------------------------- rows per collection


@pytest.mark.parametrize(
    ("fields", "status", "ok"),
    [
        ({"rows_collected": 7100}, "complète", True),
        ({"rows_collected": 40}, "incomplète", False),
        ({"rows_collected": 0}, "aucune ligne", False),
        ({"rows_collected": 0, "max_pages": 1}, "aucune ligne", False),
        ({"rows_collected": 40, "max_pages": 1}, "collecte partielle volontaire", True),
        ({"rows_collected": None}, "non mesuré", True),
        ({"rows_collected": 40, "rows_before": 0}, "première collecte", True),
    ],
)
def test_collected_rows(fields, status, ok):
    result = monitoring.collected_rows({"rawg": collection(**fields)}, "rawg")
    assert (result["status"], result["ok"]) == (status, ok)


def test_collected_rows_at_the_threshold():
    at_limit = collection(rows_collected=90, rows_before=100)
    below = collection(rows_collected=89, rows_before=100)
    assert monitoring.collected_rows({"rawg": at_limit}, "rawg")["ok"]
    assert not monitoring.collected_rows({"rawg": below}, "rawg")["ok"]


# ---------------------------------------------------------------- missing values


def test_every_column_of_the_table_has_a_threshold():
    assert list(monitoring.MAX_MISSING_GAMES) == transform.GAMES_COLUMNS


def missing_value_problems(games: pd.DataFrame) -> list[str]:
    results = monitoring.missing_values(games, monitoring.MAX_MISSING_GAMES)
    return monitoring.failed_checks(
        {"freshness": {}, "collected_rows": {}, "missing_values": {"games": results}}
    )


def test_table_at_the_thresholds_passes_and_an_emptied_column_is_named():
    # A made-up table, not the committed one: old or poor data must not block a pull request.
    rows = 1000
    games = pd.DataFrame(
        {
            column: [None] * round(share * rows) + [1] * (rows - round(share * rows))
            for column, share in monitoring.MAX_MISSING_GAMES.items()
        }
    )
    assert missing_value_problems(games) == []

    for column in transform.GAMES_COLUMNS:  # even the columns that are nearly empty
        problems = missing_value_problems(games.assign(**{column: None}))
        assert len(problems) == 1
        assert problems[0].startswith(f"games.{column} : 100.0%")


def test_absent_column_and_empty_table_count_as_missing():
    assert not monitoring.missing_values(pd.DataFrame({"a": [1]}), {"b": 0.5})["b"]["ok"]
    assert not monitoring.missing_values(pd.DataFrame({"b": []}), {"b": 0.5})["b"]["ok"]


def raw_rawg(rows: int = 200) -> pd.DataFrame:
    rng = np.random.default_rng(0)
    return pd.DataFrame(
        {
            "id": range(1, rows + 1),
            "name": [f"Game {i}" for i in range(rows)],
            "released": [f"{year}-06-15" for year in rng.integers(2000, 2025, rows)],
            "metacritic": rng.integers(40, 100, rows),
            "rating": rng.uniform(2, 5, rows).round(2),
            "ratings_count": rng.integers(1, 5000, rows),
        }
    )


def test_a_rawg_rating_without_votes_is_a_missing_value():
    raw = raw_rawg(4).assign(rating=[4.0, 0.0, 3.0, 0.0], ratings_count=[10, 0, 5, 0])
    results = monitoring.missing_values(monitoring.prepare_rawg(raw), monitoring.MAX_MISSING_RAWG)
    assert results["rating"]["missing_share"] == 0.5
    assert not results["rating"]["ok"]
    assert results["metacritic"]["ok"]


# ---------------------------------------------------------------- drift


def test_no_drift_between_two_identical_collections(tmp_path):
    table = monitoring.drift_table("rawg", raw_rawg())
    result = monitoring.drift_report("rawg", table, table, tmp_path / "page.html")
    assert set(result) == set(monitoring.DRIFT_COLUMNS["rawg"]["numbers"])
    assert all(column["drifted"] is False for column in result.values())
    assert (tmp_path / "page.html").exists()


def test_drift_flags_only_the_shifted_column(tmp_path):
    raw = raw_rawg()
    shifted = raw.assign(rating=raw["rating"] / 5)  # a rating on the wrong scale
    tables = [monitoring.drift_table("rawg", df) for df in (raw, shifted)]
    result = monitoring.drift_report("rawg", *tables, tmp_path / "page.html")
    assert [name for name, column in result.items() if column["drifted"]] == ["rating"]
    assert result["rating"]["threshold"] == monitoring.DRIFT_THRESHOLD


def test_drift_ignores_an_empty_column(tmp_path):
    raw = raw_rawg()
    tables = [monitoring.drift_table("rawg", df) for df in (raw, raw.assign(metacritic=None))]
    result = monitoring.drift_report("rawg", *tables, tmp_path / "page.html")
    assert result["metacritic"] == {"score": None, "threshold": None, "drifted": None}
    assert result["rating"]["drifted"] is False


def test_drift_of_the_vgchartz_consoles(tmp_path):
    def games(consoles: list[str]) -> pd.DataFrame:
        rows = [
            {
                "Pos": str(i),
                "Game ID": str(i),
                "Game": f"Game {i}",
                "Console": consoles[i % len(consoles)],
                "Critic Score": f"{5 + i % 5}.0",
            }
            for i in range(1, 101)
        ]
        return monitoring.drift_table("vgchartz", raw_vgchartz(rows))

    page = tmp_path / "page.html"
    result = monitoring.drift_report("vgchartz", games(["Wii", "PS2"]), games(["PS5"]), page)
    assert result["platform"]["drifted"]
    assert result["critic_score"]["drifted"] is False
    assert result["shipped_m"]["score"] is None  # only N/A in this sample


# ---------------------------------------------------------------- the whole command


def write_data(folder: Path, entry: dict | None, previous: pd.DataFrame | None = None) -> Path:
    """A small data folder: a RAWG copy, a games table without missing values, a collection."""
    frozen, processed = folder / "data" / "frozen", folder / "data" / "processed"
    frozen.mkdir(parents=True)
    processed.mkdir()
    raw_rawg().to_json(frozen / ingest.RAWG_FILE, orient="records")
    if previous is not None:
        previous.to_json(frozen / "rawg_previous.json", orient="records")
    pd.DataFrame({column: [1, 2] for column in transform.GAMES_COLUMNS}).to_parquet(
        processed / pipeline.OUTPUT_NAME
    )
    monitoring.write_metadata(
        {"vgchartz_last_update": "2026-12-04"}, processed / monitoring.METADATA_NAME
    )
    if entry is not None:
        (frozen / ingest.COLLECTIONS_FILE).write_text(json.dumps({"rawg": entry}))
    return folder / "data"


def test_run_without_previous_collection_says_so_and_still_writes_a_page(tmp_path):
    data_dir = write_data(tmp_path, collection(rows_collected=None))
    summary = monitoring.run(data_dir, tmp_path / "reports", now=NOW)
    assert summary["failed_checks"] == []
    assert summary["drift"]["rawg"]["status"] == "non disponible"
    assert summary["drift"]["rawg"]["columns"] == {}
    assert (tmp_path / "reports" / "monitoring.html").stat().st_size > 0
    written = (tmp_path / "reports" / monitoring.SUMMARY_NAME).read_text(encoding="utf-8")
    assert json.loads(written) == summary
    assert "NaN" not in written


def test_drift_alone_is_not_a_failed_check(tmp_path):
    previous = raw_rawg().assign(rating=lambda df: df["rating"] / 5).head(100)
    summary = monitoring.run(
        write_data(tmp_path, collection(), previous), tmp_path / "reports", now=NOW
    )
    drift = summary["drift"]["rawg"]
    assert drift["status"] == "calculée"
    assert drift["columns"]["rating"]["drifted"]
    assert drift["rows"]["drifted"]  # 100 games, then 200
    assert summary["failed_checks"] == []
    assert summary["warnings"] == []


def test_drift_after_an_incomplete_collection_is_not_interpretable(tmp_path):
    data_dir = write_data(tmp_path, collection(rows_collected=40), raw_rawg())
    summary = monitoring.run(data_dir, tmp_path / "reports", now=NOW)
    assert summary["drift"]["rawg"]["status"] == "non interprétable"
    assert len(summary["failed_checks"]) == 1


def summary_with(collections: dict, games: pd.DataFrame | None = None) -> dict:
    limits = {"publisher": monitoring.MAX_MISSING_GAMES["publisher"]}
    games = pd.DataFrame({"publisher": ["Nintendo"]}) if games is None else games
    return {
        "freshness": {
            source: monitoring.collection_freshness(collections, source, now=NOW)
            for source in monitoring.SOURCES
        },
        "collected_rows": {
            source: monitoring.collected_rows(collections, source) for source in monitoring.SOURCES
        },
        "missing_values": {"games": monitoring.missing_values(games, limits)},
    }


def test_failed_checks_returns_one_message_per_problem():
    good = {"rawg": collection(), "vgchartz": collection()}
    assert monitoring.failed_checks(summary_with(good)) == []

    old = {**good, "rawg": collection("2026-12-16T12:00:00+00:00")}
    assert len(monitoring.failed_checks(summary_with(old))) == 1

    problems = monitoring.failed_checks(summary_with(good, pd.DataFrame({"publisher": [None]})))
    assert len(problems) == 1
    assert "publisher" in problems[0]


def test_vgchartz_problems_are_warnings_except_zero_rows():
    good = {"rawg": collection()}
    old_and_partial = {
        **good,
        "vgchartz": collection("2026-01-01T00:00:00+00:00", rows_collected=100),
    }
    assert monitoring.failed_checks(summary_with(old_and_partial)) == []
    assert len(monitoring.warnings(summary_with(old_and_partial))) == 2

    empty = {**good, "vgchartz": collection(rows_collected=0)}
    assert len(monitoring.failed_checks(summary_with(empty))) == 1
    assert monitoring.warnings(summary_with(empty)) == []


def test_json_ready_converts_numpy_values_and_nan():
    value = {"a": np.int64(3), "b": [np.float64("nan"), np.bool_(True)], "c": float("inf")}
    assert monitoring.json_ready(value) == {"a": 3, "b": [None, True], "c": None}


def run_main(monkeypatch, data_dir: Path, reports_dir: Path, *options: str) -> None:
    monkeypatch.setenv("DATA_DIR", str(data_dir))
    monkeypatch.setattr("sys.argv", ["monitoring", "--reports-dir", str(reports_dir), *options])
    monitoring.main()


def test_main_check_exits_with_code_1_on_an_incomplete_collection(tmp_path, monkeypatch, caplog):
    today = datetime.now(UTC).isoformat(timespec="seconds")
    data_dir = write_data(tmp_path, collection(today, rows_collected=40))
    reports = tmp_path / "reports"

    run_main(monkeypatch, data_dir, reports)  # without --check: the alert is only logged
    assert "CHECK FAILED: RAWG : collecte incomplète, 40 lignes pour 7141" in caplog.text

    with pytest.raises(SystemExit) as exit_info:
        run_main(monkeypatch, data_dir, reports, "--check")
    assert exit_info.value.code == 1
    assert (reports / monitoring.SUMMARY_NAME).exists()  # the report is written before the exit


def test_main_check_passes_on_a_complete_collection(tmp_path, monkeypatch):
    today = datetime.now(UTC).isoformat(timespec="seconds")
    run_main(monkeypatch, write_data(tmp_path, collection(today)), tmp_path / "reports", "--check")
