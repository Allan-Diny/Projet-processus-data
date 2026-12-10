"""Read the project settings from config.toml (and from environment variables)."""

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config.toml"


@dataclass(frozen=True)
class VGChartzSettings:
    home_page_url: str
    gamedb_url: str
    max_retries: int
    max_workers: int
    timeout_seconds: float


@dataclass(frozen=True)
class RawgSettings:
    url: str
    page_size: int
    max_pages: int
    metacritic: str
    ordering: str
    timeout_seconds: float


@dataclass(frozen=True)
class Config:
    data_dir: Path
    vgchartz: VGChartzSettings
    rawg: RawgSettings


def load_config(path: Path | None = None) -> Config:
    """Load the settings. DATA_DIR, when set, wins over the value in the file."""
    path = path or DEFAULT_CONFIG_PATH
    with open(path, "rb") as file:
        raw = tomllib.load(file)

    data_dir = Path(os.environ.get("DATA_DIR") or raw["paths"]["data_dir"])
    if not data_dir.is_absolute():
        data_dir = path.parent / data_dir

    vg, rawg = raw["vgchartz"], raw["rawg"]
    return Config(
        data_dir=data_dir,
        vgchartz=VGChartzSettings(
            home_page_url=vg["home_page_url"],
            gamedb_url=vg["gamedb_url"],
            max_retries=int(vg["max_retries"]),
            max_workers=int(vg["max_workers"]),
            timeout_seconds=float(vg["timeout_seconds"]),
        ),
        rawg=RawgSettings(
            url=rawg["url"],
            page_size=int(rawg["page_size"]),
            max_pages=int(rawg["max_pages"]),
            metacritic=str(rawg["metacritic"]),
            ordering=str(rawg["ordering"]),
            timeout_seconds=float(rawg["timeout_seconds"]),
        ),
    )


def rawg_api_key() -> str:
    """The RAWG key, read from the environment only. Fails with a clear message when absent."""
    key = os.environ.get("RAWG_API_KEY")
    if not key:
        raise RuntimeError(
            'RAWG_API_KEY is not set. See the README, section "Clés d\'API" '
            "(.env file on your laptop, repository secret on GitHub)."
        )
    return key
