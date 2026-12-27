"""Step 1 of the pipeline: get the raw data, from the sources or from the frozen copies.

Refresh a frozen copy (writes data/frozen/vgchartz.json or data/frozen/rawg.json):

python -m projet.ingest vgchartz               # scrape every page (about 25 minutes)
python -m projet.ingest vgchartz --max-pages 5
python -m projet.ingest rawg                   # needs RAWG_API_KEY

Each collection is also recorded in data/frozen/collections.json (date, rows collected), and the
copy it replaces is kept next to it (*_previous.json): both are read by projet.monitoring.
"""

import argparse
import json
import logging
import random
import re
import shutil
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urljoin

import httpx
import pandas as pd
import requests
from bs4 import BeautifulSoup

from projet.config import RawgSettings, VGChartzSettings, load_config, rawg_api_key

logger = logging.getLogger("projet")

VGCHARTZ_FILE = "vgchartz.json"
RAWG_FILE = "rawg.json"
COLLECTIONS_FILE = "collections.json"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "fr-FR,fr;q=0.9,en-US;q=0.8,en;q=0.7",
}

# VGChartz table: 11 cells per game row. Cells 2 (title) and 3 (console) are parsed apart.
N_TDS = 11
TEXT_COLS = {
    0: "Pos",
    4: "Publisher",
    5: "VGChartz Score",
    6: "Critic Score",
    7: "User Score",
    8: "Total Shipped",
    9: "Release Date",
    10: "Last Update",
}
VGCHARTZ_COLUMNS = [*TEXT_COLS.values(), "Game", "Game URL", "Game ID", "Console", "Page"]

# The RAWG fields kept in the frozen copy (the API returns many more, with nested lists).
RAWG_COLUMNS = ["id", "slug", "name", "released", "metacritic", "rating", "ratings_count", "added"]


# ---------------------------------------------------------------- frozen copies


def load_frozen(data_dir: Path) -> tuple[pd.DataFrame, pd.DataFrame | None]:
    """Read the frozen copies. Works without internet. RAWG is None when not yet collected."""
    frozen = Path(data_dir) / "frozen"
    vgchartz = read_raw_json(frozen / VGCHARTZ_FILE)
    rawg_path = frozen / RAWG_FILE
    rawg = read_raw_json(rawg_path) if rawg_path.exists() else None
    return vgchartz, rawg


def read_raw_json(path: Path) -> pd.DataFrame:
    """Read a raw file as text, as it was collected: no type guessing, no date parsing."""
    return pd.read_json(path, dtype=False, convert_dates=False)


def save_frozen(df: pd.DataFrame, path: Path, key: str) -> pd.DataFrame:
    """Merge the new rows into the frozen copy, then write it. Returns what was written.

    A partial collection (--max-pages, or pages that failed) only updates the rows it found:
    the other rows of the frozen copy are kept. When a row is in both, the new one wins.
    """
    if path.exists():
        existing = read_raw_json(path)
        df = pd.concat([existing, df], ignore_index=True)
    df = df.assign(_key=df[key].astype(str)).drop_duplicates("_key", keep="last")
    df = df.drop(columns="_key").reset_index(drop=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_json(path, orient="records", force_ascii=False, indent=2)
    return df


def previous_path(path: Path) -> Path:
    """Where the copy before the last collection is kept: rawg.json -> rawg_previous.json."""
    return path.with_name(f"{path.stem}_previous{path.suffix}")


def load_collections(frozen: Path) -> dict:
    """The last collection of each source, or {} when none was recorded."""
    path = Path(frozen) / COLLECTIONS_FILE
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def record_collection(
    frozen: Path,
    source: str,
    rows_collected: int,
    rows_before: int,
    max_pages: int | None = None,
    now: datetime | None = None,
) -> None:
    """Write what a collection found, BEFORE the merge with the frozen copy.

    The merge keeps the old rows, so the size of the frozen copy never shows a failed collection.
    """
    collections = load_collections(frozen)
    collections[source] = {
        "collected_at": (now or datetime.now(UTC)).isoformat(timespec="seconds"),
        "rows_collected": rows_collected,
        "rows_before": rows_before,
        "max_pages": max_pages,
    }
    frozen.mkdir(parents=True, exist_ok=True)
    (frozen / COLLECTIONS_FILE).write_text(
        json.dumps(collections, indent=2) + "\n", encoding="utf-8"
    )


# ---------------------------------------------------------------- VGChartz (scraping)


def fetch_soup(client: httpx.Client, url: str, max_retries: int) -> BeautifulSoup | None:
    """Download a VGChartz page. Retries with a growing pause; None on a definitive 4xx error."""
    for attempt in range(max_retries):
        try:
            response = client.get(url)
            if 400 <= response.status_code < 500 and response.status_code != 429:
                logger.warning("HTTP %d (abandon) : %s", response.status_code, url)
                return None
            response.raise_for_status()
            return BeautifulSoup(response.text, "lxml")
        except httpx.HTTPError as error:
            wait = 2**attempt + random.uniform(0, 1)
            logger.warning(
                "Tentative %d/%d échouée (%s) -> pause %.1fs", attempt + 1, max_retries, error, wait
            )
            time.sleep(wait)
    return None


def get_pagination(client: httpx.Client, settings: VGChartzSettings) -> tuple[str, int]:
    """Return the address template of the result pages ('...page={page}...') and the last page."""
    soup = fetch_soup(client, settings.gamedb_url, settings.max_retries)
    if soup is None:
        raise RuntimeError("Chargement de VGChartz impossible")
    first_row = soup.select_one("div#generalBody table tr")
    if first_row is None:
        raise RuntimeError("Tableau introuvable : vérifier le sélecteur")
    # Pagination links only (the A-Z links have an alphasort parameter)
    links = [
        a.get("href")
        for a in first_row.select("a[href*='page=']")
        if "alphasort" not in a.get("href", "")
    ]
    if not links:
        raise RuntimeError("Pagination introuvable : vérifier le sélecteur")
    pages = {int(re.search(r"page=(\d+)", href).group(1)): href for href in links}
    max_page = max(pages)
    last_link = urljoin(settings.home_page_url, pages[max_page])
    template = re.sub(r"page=\d+", "page={page}", last_link)
    return template, max_page


def extract_console(td) -> str | None:
    """The console is only given as a picture: use its alt text, or its file name."""
    img = td.find("img")
    if img is None:
        return None
    alt = (img.get("alt") or "").strip()
    if alt:
        return alt
    stem = Path((img.get("src") or "").split("?")[0]).stem
    return re.sub(r"_[a-z]$", "", stem) or None


def extract_title(td, home_page_url: str) -> tuple[str | None, str | None, str | None]:
    """Return (title, address of the game page, VGChartz game id)."""
    a = td.find("a", href=re.compile(r"/game/"))
    if a is None:
        return td.get_text(" ", strip=True) or None, None, None
    url = urljoin(home_page_url, a.get("href"))
    match = re.search(r"/game/(\d+)", url)
    return a.get_text(" ", strip=True), url, (match.group(1) if match else None)


def parse_page(soup: BeautifulSoup, page_num: int, home_page_url: str) -> tuple[list[dict], int]:
    """Extract the game rows of one result page. Returns (rows, number of rejected rows)."""
    table = soup.select_one("div#generalBody table")
    if table is None:
        raise ValueError(f"Page {page_num} : tableau introuvable")

    rows, rejected = [], 0
    for tr in table.find_all("tr"):
        tds = tr.find_all("td", recursive=False)
        if not tds:
            continue
        if len(tds) != N_TDS or not tds[0].get_text(strip=True).isdigit():
            rejected += 1
            continue
        row = {col: tds[i].get_text(strip=True) for i, col in TEXT_COLS.items()}
        row["Game"], row["Game URL"], row["Game ID"] = extract_title(tds[2], home_page_url)
        row["Console"] = extract_console(tds[3])
        row["Page"] = page_num
        rows.append(row)
    return rows, rejected


def scrape_page(
    client: httpx.Client, template: str, page_num: int, settings: VGChartzSettings
) -> tuple[list[dict], int]:
    time.sleep(random.uniform(0.5, 1.5))  # be gentle with the site
    soup = fetch_soup(client, template.format(page=page_num), settings.max_retries)
    if soup is None:
        raise RuntimeError(f"Page {page_num} : échec du téléchargement")
    rows, rejected = parse_page(soup, page_num, settings.home_page_url)
    if not rows:
        raise RuntimeError(f"Page {page_num} : aucune ligne extraite")
    return rows, rejected


def scrape_pages(
    client: httpx.Client, template: str, pages: list[int], settings: VGChartzSettings
) -> tuple[list[dict], list[int]]:
    all_rows: list[dict] = []
    failed: list[int] = []
    with ThreadPoolExecutor(max_workers=settings.max_workers) as executor:
        futures = {executor.submit(scrape_page, client, template, p, settings): p for p in pages}
        for i, future in enumerate(as_completed(futures), 1):
            page = futures[future]
            try:
                rows, rejected = future.result()
                all_rows.extend(rows)
                if rejected:
                    logger.info("Page %d : %d ligne(s) rejetée(s)", page, rejected)
            except Exception as error:  # one failed page must not stop the others
                failed.append(page)
                logger.warning("Erreur : %s", error)
            if i % 50 == 0:
                logger.info("%d/%d pages traitées", i, len(pages))
    return all_rows, sorted(failed)


def fetch_vgchartz(settings: VGChartzSettings, max_pages: int | None = None) -> pd.DataFrame:
    """Scrape the VGChartz game database. Raw text columns, one row per game and console."""
    with httpx.Client(
        headers=HEADERS, timeout=settings.timeout_seconds, follow_redirects=True
    ) as client:
        template, max_page = get_pagination(client, settings)
        if max_pages is not None:
            max_page = min(max_page, max_pages)
        logger.info("%d pages à traiter", max_page)

        all_rows, failed = scrape_pages(client, template, list(range(1, max_page + 1)), settings)
        if failed:  # second pass: only the pages that failed
            logger.info("Nouvelle tentative pour %d page(s)", len(failed))
            rows, failed = scrape_pages(client, template, failed, settings)
            all_rows.extend(rows)

    if failed:
        logger.warning("Collecte VGChartz INCOMPLÈTE : %d page(s) manquante(s)", len(failed))
    df = pd.DataFrame(all_rows, columns=VGCHARTZ_COLUMNS)
    df["Pos"] = df["Pos"].astype(int)
    return df.sort_values("Pos").drop_duplicates(subset="Pos").reset_index(drop=True)


# ---------------------------------------------------------------- RAWG (API)


def request_rawg(params: dict, settings: RawgSettings, api_key: str) -> dict | None:
    """One page of the RAWG API. Retries on network errors; None on a definitive 4xx error."""
    for attempt in range(4):
        try:
            response = requests.get(
                settings.url, params={"key": api_key, **params}, timeout=settings.timeout_seconds
            )
            if 400 <= response.status_code < 500 and response.status_code != 429:
                logger.warning(
                    "HTTP %d (abandon) : page %s", response.status_code, params.get("page")
                )
                return None
            response.raise_for_status()
            return response.json()
        except requests.RequestException as error:
            wait = 5 * (attempt + 1)
            logger.warning("Tentative %d/4 échouée (%s) -> pause %ds", attempt + 1, error, wait)
            time.sleep(wait)
    return None


def fetch_rawg(settings: RawgSettings, api_key: str, max_pages: int | None = None) -> pd.DataFrame:
    """Download games with a press score from RAWG, most popular first."""
    max_pages = max_pages or settings.max_pages
    games: list[dict] = []
    complete = False
    for page in range(1, max_pages + 1):
        data = request_rawg(
            {
                "page_size": settings.page_size,
                "page": page,
                "metacritic": settings.metacritic,
                "ordering": settings.ordering,
            },
            settings,
            api_key,
        )
        if data is None:
            logger.warning("Arrêt de la collecte RAWG à la page %d", page)
            break
        results = data.get("results") or []
        games.extend(results)
        if not results or data.get("next") is None:
            complete = True
            break
        if page % 50 == 0:
            logger.info("%d pages traitées, %d jeux", page, len(games))
        time.sleep(0.5)

    logger.info("Collecte RAWG %s : %d jeux", "complète" if complete else "partielle", len(games))
    df = pd.DataFrame(games).reindex(columns=RAWG_COLUMNS)
    return df.drop_duplicates(subset="id").reset_index(drop=True)


# ---------------------------------------------------------------- command line


def main() -> None:
    parser = argparse.ArgumentParser(description="Refresh one frozen copy in data/frozen/.")
    parser.add_argument("source", choices=["vgchartz", "rawg"])
    parser.add_argument("--max-pages", type=int, default=None)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    config = load_config()
    frozen = config.data_dir / "frozen"
    if args.source == "vgchartz":
        df = fetch_vgchartz(config.vgchartz, max_pages=args.max_pages)
        path, key = frozen / VGCHARTZ_FILE, "Game ID"
    else:
        df = fetch_rawg(config.rawg, rawg_api_key(), max_pages=args.max_pages)
        path, key = frozen / RAWG_FILE, "id"
    rows_before = len(read_raw_json(path)) if path.exists() else 0
    record_collection(frozen, args.source, len(df), rows_before, args.max_pages)
    if df.empty:
        raise SystemExit("Nothing was collected: the frozen copy is left unchanged.")
    if path.exists():
        shutil.copyfile(path, previous_path(path))
    written = save_frozen(df, path, key)
    logger.info("%d rows collected, %d rows written to %s", len(df), len(written), path)


if __name__ == "__main__":
    main()
