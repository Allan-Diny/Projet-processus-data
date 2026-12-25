import shutil
from pathlib import Path

import pandas as pd
import pytest

from projet import ingest, monitoring, pipeline

FROZEN = Path(__file__).resolve().parents[1] / "data" / "frozen"


def data_dir_with_frozen_copy(folder: Path) -> Path:
    (folder / "frozen").mkdir(parents=True)
    shutil.copy(FROZEN / ingest.VGCHARTZ_FILE, folder / "frozen" / ingest.VGCHARTZ_FILE)
    return folder


def test_pipeline_frozen_runs_offline(tmp_path, no_internet):
    table = pd.read_parquet(pipeline.run("frozen", data_dir_with_frozen_copy(tmp_path)))
    assert len(table) > 60_000
    assert (table["platform"] != "Series").all()


def test_pipeline_writes_the_build_date_next_to_the_table(tmp_path, no_internet):
    output = pipeline.run("frozen", data_dir_with_frozen_copy(tmp_path))
    metadata = monitoring.load_metadata(output.parent / monitoring.METADATA_NAME)
    assert metadata["table_rows"] == len(pd.read_parquet(output))
    assert monitoring.freshness(metadata)["ok"]  # built a moment ago


def test_pipeline_is_idempotent(tmp_path, no_internet):
    data_dir = data_dir_with_frozen_copy(tmp_path)
    first = pd.read_parquet(pipeline.run("frozen", data_dir))
    second = pd.read_parquet(pipeline.run("frozen", data_dir))
    assert len(second) == len(first)
    assert second["game_id"].is_unique


def test_pipeline_works_in_path_with_spaces_and_accents(tmp_path, no_internet):
    folder = tmp_path / "Mes données 2026"
    folder.mkdir()
    output = pipeline.run("frozen", data_dir_with_frozen_copy(folder))
    assert output.is_relative_to(folder)
    assert len(pd.read_parquet(output)) > 60_000


def test_pipeline_uses_the_frozen_rawg_copy_when_present(tmp_path, no_internet):
    data_dir = data_dir_with_frozen_copy(tmp_path)
    rawg = pd.DataFrame(
        {
            "id": [3498],
            "name": ["Grand Theft Auto V"],
            "metacritic": [92],
            "rating": [4.47],
            "ratings_count": [7000],
        }
    )
    ingest.save_frozen(rawg, data_dir / "frozen" / ingest.RAWG_FILE, key="id")

    table = pd.read_parquet(pipeline.run("frozen", data_dir))

    gta = table[table["title"] == "Grand Theft Auto V"]
    assert len(gta) > 1  # every platform of the game
    assert (gta["rawg_metacritic"] == 92).all()


def test_merge_with_existing_keeps_new_rows_and_sorts(tmp_path):
    output_path = tmp_path / "games.parquet"
    old = pd.DataFrame(
        {
            "game_id": [1, 2],
            "title_key": ["a", "b"],
            "platform": ["PC", "PC"],
            "shipped_m": [1.0, 2.0],
        }
    )
    old.to_parquet(output_path, index=False)
    new = pd.DataFrame(
        {
            "game_id": [3, 2],
            "title_key": ["c", "b"],
            "platform": ["PC", "PC"],
            "shipped_m": [3.0, 2.5],
        }
    )

    merged = pipeline.merge_with_existing(new, output_path)

    assert merged["game_id"].tolist() == [1, 2, 3]
    assert merged["shipped_m"].tolist() == [1.0, 2.5, 3.0]  # game 2 was updated


def test_main_exits_with_code_1_and_saves_nothing_on_invalid_data(
    tmp_path, monkeypatch, no_internet
):
    data_dir = data_dir_with_frozen_copy(tmp_path)
    path = data_dir / "frozen" / ingest.VGCHARTZ_FILE
    raw = ingest.read_raw_json(path)
    raw.loc[0, "Total Shipped"] = "-40m"
    raw.to_json(path, orient="records", force_ascii=False)

    monkeypatch.setenv("DATA_DIR", str(data_dir))
    monkeypatch.setattr("sys.argv", ["pipeline", "--source", "frozen"])

    with pytest.raises(SystemExit) as exit_info:
        pipeline.main()

    assert exit_info.value.code == 1
    assert not (data_dir / "processed" / pipeline.OUTPUT_NAME).exists()
