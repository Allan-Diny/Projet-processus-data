"""Run the whole pipeline with one command:

python -m projet.pipeline                    # from the frozen copies in data/frozen/ (offline)
python -m projet.pipeline --source live      # scrape VGChartz and call RAWG (long, needs the key)

ingest -> validate -> transform -> validate -> save (data/processed/games.parquet)
"""

import argparse
import logging
import sys
from pathlib import Path

import pandas as pd
import pandera.errors

from projet import ingest, monitoring, transform, validate
from projet.config import load_config, rawg_api_key

logger = logging.getLogger("projet")
OUTPUT_NAME = "games.parquet"


def merge_with_existing(new: pd.DataFrame, output_path: Path) -> pd.DataFrame:
    """Add the new rows to the table already on disk, so the pipeline can run any number of times.

    When a game is both in the file and in the new data, the new row wins: its sales, scores
    and RAWG match may have been updated since the last run.
    """
    if output_path.exists():
        existing = pd.read_parquet(output_path)
        new = pd.concat([existing, new], ignore_index=True).drop_duplicates("game_id", keep="last")
        # A game re-listed under a new id replaces the old entry for the same platform.
        new = new.drop_duplicates(["title_key", "platform"], keep="last")
    return new.sort_values("game_id").reset_index(drop=True)


def run(source: str, data_dir: Path, max_pages: int | None = None) -> Path:
    """Ingest, validate, transform, validate again, save. Returns the path of the output file."""
    data_dir = Path(data_dir)
    config = load_config()

    if source == "frozen":
        raw_vgchartz, raw_rawg = ingest.load_frozen(data_dir)
    elif source == "live":
        raw_vgchartz = ingest.fetch_vgchartz(config.vgchartz, max_pages=max_pages)
        raw_rawg = ingest.fetch_rawg(config.rawg, rawg_api_key(), max_pages=max_pages)
    else:
        raise ValueError(f"Unknown source {source!r}: use 'frozen' or 'live'")
    logger.info(
        "ingest: %d VGChartz rows, %s RAWG rows (source=%s)",
        len(raw_vgchartz),
        "no" if raw_rawg is None else len(raw_rawg),
        source,
    )

    validate.validate_vgchartz(raw_vgchartz)
    if raw_rawg is not None:
        validate.validate_rawg(raw_rawg)
    logger.info("validate: raw data is valid")

    vgchartz = transform.clean_vgchartz(raw_vgchartz)
    rawg = None if raw_rawg is None else transform.clean_rawg(raw_rawg)
    games = transform.build_games_table(vgchartz, rawg)
    logger.info(
        "transform: %d rows, %d with a critic score, %d with sales, %d matched in RAWG",
        len(games),
        games["critic_score"].notna().sum(),
        games["shipped_m"].notna().sum(),
        games["rawg_id"].notna().sum(),
    )

    output_path = data_dir / "processed" / OUTPUT_NAME
    result = validate.validate_games(merge_with_existing(games, output_path))
    logger.info("validate: games table is valid")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    result.to_parquet(output_path, index=False)
    logger.info("save: %d rows written to %s", len(result), output_path)

    # When the table was built, and from what: read by the application (freshness banner).
    metadata = monitoring.build_metadata(raw_vgchartz, raw_rawg, result)
    monitoring.write_metadata(metadata, output_path.parent / monitoring.METADATA_NAME)
    return output_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Build the games table.")
    parser.add_argument("--source", choices=["frozen", "live"], default="frozen")
    parser.add_argument(
        "--max-pages", type=int, default=None, help="with --source live: pages per source"
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        run(args.source, load_config().data_dir, max_pages=args.max_pages)
    except pandera.errors.SchemaErrors as error:
        problems = error.failure_cases[["column", "check", "failure_case"]]
        logger.error(
            "validation failed, nothing was saved. %d problem(s), first ones:\n%s",
            len(problems),
            problems.head(10).to_string(index=False),
        )
        sys.exit(1)


if __name__ == "__main__":
    main()
