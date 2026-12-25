"""Watch the data: how old is the games table? (more checks come with TP6)

The pipeline writes data/processed/metadata.json next to the table: when the table was built
and how much data it was built from. The application reads that file to show a freshness banner.
"""

import json
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from projet import transform

METADATA_NAME = "metadata.json"
# RAWG is refreshed every Monday (refresh.yml): older than 8 days, the refresh is late.
MAX_AGE_DAYS = 8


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
