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

    vg, rawg, kpis = raw["vgchartz"], raw["rawg"], raw["kpis"]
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
        kpis=KpiSettings(
            min_votes=int(kpis["min_votes"]),
            study_years=(int(kpis["study_years"][0]), int(kpis["study_years"][1])),
            rawg_rating_scale=float(kpis["rawg_rating_scale"]),
            vgchartz_score_scale=float(kpis["vgchartz_score_scale"]),
            close_scores_points=float(kpis["close_scores_points"]),
            press_high_band=_band(kpis["press_high_band"]),
            press_reference_band=_band(kpis["press_reference_band"]),
            players_high_band=_band(kpis["players_high_band"]),
            players_reference_band=_band(kpis["players_reference_band"]),
            min_games_per_year=int(kpis["min_games_per_year"]),
            big_publisher_min_games=int(kpis["big_publisher_min_games"]),
            year_end_months=tuple(int(month) for month in kpis["year_end_months"]),
            median_rank=float(kpis["median_rank"]),
            quadrant_labels=tuple(str(label) for label in kpis["quadrant_labels"]),
            publisher_labels=tuple(str(label) for label in kpis["publisher_labels"]),
            press_bands=tuple(float(edge) for edge in kpis["press_bands"]),
            players_bands=tuple(float(edge) for edge in kpis["players_bands"]),
        ),
    )


@dataclass(frozen=True)
class KpiSettings:
    min_votes: int
    study_years: tuple[int, int]
    rawg_rating_scale: float
    vgchartz_score_scale: float
    close_scores_points: float
    press_high_band: tuple[float, float]
    press_reference_band: tuple[float, float]
    players_high_band: tuple[float, float]
    players_reference_band: tuple[float, float]
    min_games_per_year: int
    big_publisher_min_games: int
    year_end_months: tuple[int, ...]
    median_rank: float
    quadrant_labels: tuple[str, str, str, str]
    publisher_labels: tuple[str, str]
    press_bands: tuple[float, ...] = (60, 70, 80, 90)  # tranches de Metascore (application)
    players_bands: tuple[float, ...] = (3, 3.5, 4, 4.5)  # tranches de note joueurs RAWG sur 5


@dataclass(frozen=True)
class Config:
    data_dir: Path
    vgchartz: VGChartzSettings
    rawg: RawgSettings
    kpis: KpiSettings


def _band(values) -> tuple[float, float]:
    low, high = values
    return float(low), float(high)


def rawg_api_key() -> str:
    """The RAWG key, read from the environment only. Fails with a clear message when absent."""
    key = os.environ.get("RAWG_API_KEY")
    if not key:
        raise RuntimeError(
            'RAWG_API_KEY is not set. See the README, section "Clés d\'API" '
            "(.env file on your laptop, repository secret on GitHub)."
        )
    return key
