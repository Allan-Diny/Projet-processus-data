"""Watch the data: is it fresh, is it complete, has it drifted?

python -m projet.monitoring                 # write reports/monitoring.json and monitoring.html
python -m projet.monitoring --check         # same, and exit with code 1 if a blocking check fails

The pipeline writes data/processed/metadata.json next to the table: when the table was built
and how much data it was built from. The build date is NOT the date of the data: the pipeline can
rebuild a recent table from old copies. The checks use data/frozen/collections.json, written by
projet.ingest: when each source was collected, and how many rows were found before the merge.
"""

import argparse
import json
import logging
import math
import sys
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from projet import ingest, transform
from projet.config import PROJECT_ROOT, load_config

logger = logging.getLogger("projet")

METADATA_NAME = "metadata.json"
SUMMARY_NAME = "monitoring.json"
REPORTS_DIR = PROJECT_ROOT / "reports"

SOURCES = {"rawg": ingest.RAWG_FILE, "vgchartz": ingest.VGCHARTZ_FILE}
SOURCE_LABELS = {"rawg": "RAWG", "vgchartz": "VGChartz"}
# Only RAWG is collected by the scheduled workflow. VGChartz is scraped by hand: a red run every
# Monday would not help, so its checks are warnings (except 0 rows, which is always a failure).
BLOCKING_SOURCES = {"rawg"}

# RAWG is refreshed every Monday (refresh.yml): older than 8 days, the refresh is late.
MAX_AGE_DAYS = 8
# VGChartz is collected by hand and changes slowly: a project choice, not a measure.
MAX_AGE_DAYS_VGCHARTZ = 180
MAX_AGE_DAYS_BY_SOURCE = {"rawg": MAX_AGE_DAYS, "vgchartz": MAX_AGE_DAYS_VGCHARTZ}

# Rows collected / rows of the frozen copy. For RAWG, 10% of 7 141 games is about 18 pages of the
# API: a few games removed from the site pass, a collection that stops halfway does not.
MIN_ROWS_RATIO = 0.90

# Highest accepted share of missing values, per column. The rates measured on 2026-12-25 are in
# comments. They are fixed here: a reference computed again at each run would never raise an alert.
# Rule: measured rate + 5 points; for the nearly empty columns (+ 5 points would reach 100%, or
# lose most of the values), about half of the known values lost.
MAX_MISSING_GAMES = {
    # Keys, and columns that are never empty in the schema.
    "game_id": 0.0,
    "rank": 0.0,
    "title": 0.0,
    "title_key": 0.0,
    "platform": 0.0,
    "level": 0.0,
    "publisher": 0.22,  # 17.2%
    "vgchartz_score": 0.98,  # 96.2%
    "critic_score": 0.95,  # 89.9%
    "user_score": 0.997,  # 99.4%
    "shipped_m": 0.97,  # 93.7%
    "release_date": 0.19,  # 14.1%
    "release_year": 0.19,  # 14.1%
    # 13 375 rows out of 66 525 are matched in RAWG: more missing values = a broken join.
    "rawg_id": 0.85,  # 79.9%
    "rawg_metacritic": 0.85,  # 79.9%
    "rawg_rating": 0.85,  # 80.3%
    "rawg_ratings_count": 0.85,  # 79.9%
}
MAX_MISSING_RAWG = {
    "metacritic": 0.05,  # 0%: only games with a press score are requested
    "rating": 0.085,  # 3.5%: 249 games out of 7 141 have no vote
    "ratings_count": 0.05,  # 0%
    "released": 0.05,  # 0.2%: 17 games
}

# Drift: the method is chosen explicitly. Left alone, Evidently picks a test according to the
# number of rows, and the meaning of the score changes with it. These two are distances: larger =
# more drift. The Wasserstein distance is divided by the standard deviation of the reference.
NUMBER_METHOD = "wasserstein"
CATEGORY_METHOD = "jensenshannon"
# The 80 games collected both on 2026-12-10 and 2026-12-25 moved by about 0.001 at most. Simulated:
# 10% more games drawn at random or 5% more votes give about 0.02 at most; ratings on the wrong
# scale for 10% of the games give about 0.16 or more. Many recent games at once also move the
# release year: about 0.08 for 5% more games, 0.15 for 10%. So the threshold can be passed without
# any failure, which is why drift does not block the workflow.
DRIFT_THRESHOLD = 0.1
MAX_ROWS_CHANGE = 0.10  # change in the size of the copy; same tolerance as MIN_ROWS_RATIO
DRIFT_COLUMNS = {
    "rawg": {
        "numbers": ["metacritic", "rating", "ratings_count", "released_year"],
        "categories": [],
    },
    "vgchartz": {"numbers": [*transform.SCORE_COLUMNS, "shipped_m"], "categories": ["platform"]},
}


# ---------------------------------------------------------------- metadata of the table


def build_metadata(
    raw_vgchartz: pd.DataFrame,
    raw_rawg: pd.DataFrame | None,
    games: pd.DataFrame,
    now: datetime | None = None,
) -> dict:
    """What the application needs to say how fresh the table is and what it is built from."""
    now = now or datetime.now(UTC)
    last_update = transform.parse_release_date(raw_vgchartz["Last Update"]).max()
    return {
        "built_at": now.isoformat(timespec="seconds"),
        "vgchartz_last_update": None if pd.isna(last_update) else last_update.date().isoformat(),
        "vgchartz_rows": int(len(raw_vgchartz)),
        "rawg_games": 0 if raw_rawg is None else int(len(raw_rawg)),
        "table_rows": int(len(games)),
        "rows_matched_in_rawg": int(games["rawg_id"].notna().sum()),
    }


def write_metadata(metadata: dict, path: Path) -> None:
    path.write_text(json.dumps(metadata, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def load_metadata(path: Path) -> dict | None:
    """The metadata next to the table, or None when the pipeline has not written it yet."""
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


# ---------------------------------------------------------------- freshness


def freshness(
    metadata: dict | None, now: datetime | None = None, max_age_days: float = MAX_AGE_DAYS
) -> dict:
    """Age of the table in days. ok is False when it is older than max_age_days or unknown."""
    if not metadata or not metadata.get("built_at"):
        return {"built_at": None, "age_days": None, "ok": False}
    now = now or datetime.now(UTC)
    built_at = datetime.fromisoformat(metadata["built_at"])
    age_days = (now - built_at).total_seconds() / 86400
    return {
        "built_at": metadata["built_at"],
        "age_days": round(age_days, 1),
        "ok": age_days <= max_age_days,
    }


def collection_freshness(
    collections: dict, source: str, metadata: dict | None = None, now: datetime | None = None
) -> dict:
    """Age of the last collection of a source, in days. Unknown date = not ok.

    For VGChartz only, when no collection was recorded, the most recent update of a game on the
    site is used instead; `basis` says which date it is.
    """
    now = now or datetime.now(UTC)
    max_age_days = MAX_AGE_DAYS_BY_SOURCE[source]
    date, basis = (collections.get(source) or {}).get("collected_at"), "collecte"
    if not date and source == "vgchartz":
        date, basis = (metadata or {}).get("vgchartz_last_update"), "dernière mise à jour d'un jeu"
    if not date:
        return {
            "date": None,
            "basis": None,
            "age_days": None,
            "max_age_days": max_age_days,
            "ok": False,
        }
    moment = datetime.fromisoformat(date)
    if moment.tzinfo is None:  # a date without time
        moment = moment.replace(tzinfo=UTC)
    age_days = (now - moment).total_seconds() / 86400
    return {
        "date": date,
        "basis": basis,
        "age_days": round(age_days, 1),
        "max_age_days": max_age_days,
        "ok": age_days <= max_age_days,
    }


# ---------------------------------------------------------------- completeness and quality


def collected_rows(collections: dict, source: str) -> dict:
    """Rows found by the last collection, compared with the frozen copy before the merge."""
    entry = collections.get(source) or {}
    collected, before = entry.get("rows_collected"), entry.get("rows_before")
    ratio = None
    if collected is None:
        status = "non mesuré"
    elif collected == 0:
        status = "aucune ligne"
    elif entry.get("max_pages") is not None:
        status = "collecte partielle volontaire"
    elif not before:
        status = "première collecte"
    else:
        ratio = collected / before
        status = "complète" if ratio >= MIN_ROWS_RATIO else "incomplète"
    return {
        "rows_collected": collected,
        "rows_before": before,
        "ratio": None if ratio is None else round(ratio, 4),
        "min_ratio": MIN_ROWS_RATIO,
        "status": status,
        "ok": status not in ("aucune ligne", "incomplète"),
    }


def missing_values(df: pd.DataFrame, max_missing: dict[str, float]) -> dict:
    """Share of missing values per column. An absent column, or an empty table, counts as 100%."""
    result = {}
    for column, max_share in max_missing.items():
        known = len(df) > 0 and column in df.columns
        share = float(df[column].isna().mean()) if known else 1.0
        result[column] = {
            "missing_share": round(share, 6),
            "max_share": max_share,
            "ok": share <= max_share,
        }
    return result


def prepare_rawg(raw: pd.DataFrame | None) -> pd.DataFrame:
    """The monitored RAWG columns. A rating without any vote is a missing value (clean_rawg)."""
    if raw is None:
        return pd.DataFrame(columns=[*MAX_MISSING_RAWG, "released_year"])
    df = raw.reindex(columns=list(MAX_MISSING_RAWG))
    for column in ["metacritic", "rating", "ratings_count"]:
        df[column] = pd.to_numeric(df[column], errors="coerce").astype(float)
    df["rating"] = df["rating"].where(df["ratings_count"] > 0)
    df["released"] = pd.to_datetime(df["released"], errors="coerce")
    df["released_year"] = df["released"].dt.year.astype(float)
    return df


# ---------------------------------------------------------------- drift


def drift_table(source: str, raw: pd.DataFrame) -> pd.DataFrame:
    """The columns of a raw copy that are compared between two collections."""
    columns = DRIFT_COLUMNS[source]
    df = prepare_rawg(raw) if source == "rawg" else transform.clean_vgchartz(raw)
    return df[[*columns["numbers"], *columns["categories"]]]


def drift_report(
    source: str, reference: pd.DataFrame, current: pd.DataFrame, html_path: Path
) -> dict:
    """Compare two collections with Evidently, save the HTML page, return the drift per column."""
    # Slow to import: loaded only here, so that the application and the pipeline stay fast.
    from evidently import DataDefinition, Dataset, Report
    from evidently.presets import DataDriftPreset, DataSummaryPreset

    # A column without any value on one side has no distribution to compare.
    usable = [c for c in current if current[c].notna().any() and reference[c].notna().any()]
    result = {c: {"score": None, "threshold": None, "drifted": None} for c in current}
    if not usable:
        return result

    definition = DataDefinition(
        numerical_columns=[c for c in DRIFT_COLUMNS[source]["numbers"] if c in usable],
        categorical_columns=[c for c in DRIFT_COLUMNS[source]["categories"] if c in usable],
    )
    report = Report(
        [
            DataDriftPreset(
                columns=usable,
                num_method=NUMBER_METHOD,
                num_threshold=DRIFT_THRESHOLD,
                cat_method=CATEGORY_METHOD,
                cat_threshold=DRIFT_THRESHOLD,
            ),
            DataSummaryPreset(),
        ]
    )
    snapshot = report.run(
        Dataset.from_pandas(current[usable], data_definition=definition),
        Dataset.from_pandas(reference[usable], data_definition=definition),
    )
    html_path.parent.mkdir(parents=True, exist_ok=True)
    snapshot.save_html(str(html_path))

    for metric in snapshot.dict()["metrics"]:
        config = metric.get("config", {})
        if str(config.get("type", "")).endswith("ValueDrift"):
            score, threshold = float(metric["value"]), float(config["threshold"])
            result[config["column"]] = {
                "score": round(score, 4),
                "threshold": threshold,
                "drifted": score > threshold,
            }
    return result


def summary_page(df: pd.DataFrame, html_path: Path) -> None:
    """The Evidently page when there is no previous collection: a description of the data only."""
    from evidently import Report
    from evidently.presets import DataSummaryPreset

    html_path.parent.mkdir(parents=True, exist_ok=True)
    Report([DataSummaryPreset()]).run(df, None).save_html(str(html_path))


def source_drift(source: str, frozen: Path, collection_ok: bool, html_path: Path) -> dict:
    """Drift between the current frozen copy and the one before the last collection."""
    path = frozen / SOURCES[source]
    previous = ingest.previous_path(path)
    if not path.exists() or not previous.exists():
        return {
            "status": "non disponible",
            "reason": "pas de collecte précédente à comparer",
            "rows": None,
            "columns": {},
        }
    raw_reference, raw_current = ingest.read_raw_json(previous), ingest.read_raw_json(path)
    before, now = len(raw_reference), len(raw_current)
    change = (now - before) / before if before else None
    columns = {}
    if before and now:
        columns = drift_report(
            source, drift_table(source, raw_reference), drift_table(source, raw_current), html_path
        )
    return {
        "status": "calculée" if collection_ok else "non interprétable",
        "reason": None if collection_ok else "la dernière collecte est vide ou incomplète",
        "rows": {
            "previous": before,
            "current": now,
            "change": None if change is None else round(change, 4),
            "max_change": MAX_ROWS_CHANGE,
            "drifted": None if change is None else abs(change) > MAX_ROWS_CHANGE,
        },
        "columns": columns,
    }


# ---------------------------------------------------------------- summary and alerts


def json_ready(value):
    """Plain Python values only: NumPy types are converted, NaN and infinity become null."""
    if isinstance(value, dict):
        return {str(key): json_ready(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [json_ready(item) for item in value]
    if hasattr(value, "item"):  # NumPy scalar
        value = value.item()
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def run(
    data_dir: Path | None = None, reports_dir: Path = REPORTS_DIR, now: datetime | None = None
) -> dict:
    """Compute every check, write monitoring.json and the Evidently pages in reports_dir."""
    from projet.pipeline import OUTPUT_NAME  # pipeline imports this module

    data_dir = Path(data_dir or load_config().data_dir)
    reports_dir = Path(reports_dir)
    now = now or datetime.now(UTC)
    frozen, processed = data_dir / "frozen", data_dir / "processed"

    games = pd.read_parquet(processed / OUTPUT_NAME)
    metadata = load_metadata(processed / METADATA_NAME)
    collections = ingest.load_collections(frozen)
    rawg_path = frozen / ingest.RAWG_FILE
    rawg = prepare_rawg(ingest.read_raw_json(rawg_path) if rawg_path.exists() else None)

    # One Evidently page per source: monitoring.html (RAWG, the source that is collected every
    # week) and monitoring_vgchartz.html, written only after a new collection of VGChartz.
    reports_dir.mkdir(parents=True, exist_ok=True)
    pages = {
        "rawg": reports_dir / "monitoring.html",
        "vgchartz": reports_dir / "monitoring_vgchartz.html",
    }
    for page in pages.values():
        page.unlink(missing_ok=True)  # never leave the page of an older run
    rows = {source: collected_rows(collections, source) for source in SOURCES}
    drift = {
        source: source_drift(source, frozen, rows[source]["ok"], pages[source])
        for source in SOURCES
    }
    if not pages["rawg"].exists():
        has_rawg = not rawg.dropna(how="all").empty
        summary_page(rawg.dropna(axis=1, how="all") if has_rawg else games, pages["rawg"])

    summary = {
        "generated_at": now.isoformat(timespec="seconds"),
        "table_rows": len(games),
        "freshness": {
            source: collection_freshness(collections, source, metadata, now) for source in SOURCES
        },
        "collected_rows": rows,
        "missing_values": {
            "games": missing_values(games, MAX_MISSING_GAMES),
            "rawg": missing_values(rawg, MAX_MISSING_RAWG),
        },
        "drift": drift,
    }
    summary["failed_checks"] = failed_checks(summary)
    summary["warnings"] = warnings(summary)
    summary = json_ready(summary)
    (reports_dir / SUMMARY_NAME).write_text(
        json.dumps(summary, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8"
    )
    return summary


def _freshness_message(source: str, result: dict) -> str:
    label = SOURCE_LABELS[source]
    if result["age_days"] is None:
        return f"{label} : date de collecte inconnue"
    return (
        f"{label} : données trop anciennes, {result['age_days']} jours "
        f"({result['basis']}) pour un maximum de {result['max_age_days']}"
    )


def _rows_message(source: str, result: dict) -> str:
    label = SOURCE_LABELS[source]
    if result["rows_collected"] == 0:
        return f"{label} : la dernière collecte n'a donné aucune ligne"
    return (
        f"{label} : collecte incomplète, {result['rows_collected']} lignes pour "
        f"{result['rows_before']} dans la copie ({result['ratio']:.1%}, "
        f"minimum {result['min_ratio']:.0%})"
    )


def failed_checks(summary: dict) -> list[str]:
    """The checks that must stop the scheduled workflow. Drift is reported, not blocking."""
    problems = []
    for source, result in summary["freshness"].items():
        if not result["ok"] and source in BLOCKING_SOURCES:
            problems.append(_freshness_message(source, result))
    for source, result in summary["collected_rows"].items():
        if not result["ok"] and (source in BLOCKING_SOURCES or result["rows_collected"] == 0):
            problems.append(_rows_message(source, result))
    for table, columns in summary["missing_values"].items():
        for column, result in columns.items():
            if not result["ok"]:
                problems.append(
                    f"{table}.{column} : {result['missing_share']:.1%} de valeurs manquantes "
                    f"pour un maximum de {result['max_share']:.1%}"
                )
    return problems


def warnings(summary: dict) -> list[str]:
    """The checks that failed without stopping the workflow: the VGChartz copy, made by hand."""
    messages = []
    for source, result in summary["freshness"].items():
        if not result["ok"] and source not in BLOCKING_SOURCES:
            messages.append(_freshness_message(source, result))
    for source, result in summary["collected_rows"].items():
        if not result["ok"] and source not in BLOCKING_SOURCES and result["rows_collected"] != 0:
            messages.append(_rows_message(source, result))
    return messages


def main() -> None:
    parser = argparse.ArgumentParser(description="Monitor the frozen copies and the games table.")
    parser.add_argument(
        "--check", action="store_true", help="exit with code 1 if a blocking check fails"
    )
    parser.add_argument("--reports-dir", type=Path, default=REPORTS_DIR)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    summary = run(reports_dir=args.reports_dir)
    for source in SOURCES:
        logger.info("freshness %s: %s", source, summary["freshness"][source])
        logger.info("collected rows %s: %s", source, summary["collected_rows"][source])
    for table, columns in summary["missing_values"].items():
        shares = ", ".join(
            f"{name} {result['missing_share']:.1%}" for name, result in columns.items()
        )
        logger.info("missing values %s: %s", table, shares)
    for source, result in summary["drift"].items():
        logger.info("drift %s: %s", source, result["reason"] or result["status"])
        if result["rows"]:
            logger.info("drift %s, rows: %s", source, result["rows"])
        for column, values in result["columns"].items():
            logger.info("drift %s, %s: %s", source, column, values)

    for message in summary["warnings"]:
        logger.warning("WARNING: %s", message)
    for problem in summary["failed_checks"]:
        logger.error("CHECK FAILED: %s", problem)
    if args.check and summary["failed_checks"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
