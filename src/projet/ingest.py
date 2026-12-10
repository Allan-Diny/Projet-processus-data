"""Collect the raw data: VGChartz (scraping) and RAWG (API).

python -m projet.ingest    # scrape VGChartz into data/frozen/vgchartz.json (about 25 minutes)
"""

import random
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import urljoin

import httpx
import pandas as pd
import requests
from bs4 import BeautifulSoup

from projet.config import load_config, rawg_api_key

CONFIG = load_config()  # Config from config.toml
DATA_DIR = CONFIG.data_dir  # data directory

# VGCHARTZ
VGCHARTZ_URL = CONFIG.vgchartz.gamedb_url
VGCHARTZ_HOME_PAGE_URL = CONFIG.vgchartz.home_page_url

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "fr-FR,fr;q=0.9,en-US;q=0.8,en;q=0.7",
}

MAX_RETRIES = CONFIG.vgchartz.max_retries
MAX_WORKERS = CONFIG.vgchartz.max_workers

# RAWG API
RAWG_URL = CONFIG.rawg.url
PAGE_SIZE = CONFIG.rawg.page_size


def fetch_video_games_sales(data_dir: Path, max_pages: int | None = None) -> pd.DataFrame:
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

    def fetch_soup(client: httpx.Client, url: str) -> BeautifulSoup | None:
        """Download a page and return a BeautifulSoup instance from VGChartz site"""
        for attempt in range(MAX_RETRIES):
            try:
                response = client.get(url)
                if 400 <= response.status_code < 500 and response.status_code != 429:
                    print(f"HTTP {response.status_code} (dropout) : {url}")
                    return None
                response.raise_for_status()
                return BeautifulSoup(response.text, "lxml")
            except httpx.HTTPError as e:
                wait = 2**attempt + random.uniform(0, 1)
                print(f"Attempt {attempt + 1} / {MAX_RETRIES} failed ({e}) -> break {wait:.1f}s")
                time.sleep(wait)
        return None

    def get_pagination(client: httpx.Client) -> tuple[str, int]:
        """Load number of pages from the site VGChartz"""
        soup = fetch_soup(client, VGCHARTZ_URL)
        if soup is None:
            raise RuntimeError("Loading impossible")
        first_row = soup.select_one("div#generalBody table tr")
        if first_row is None:
            raise RuntimeError("Tableau introuvable : vérifier le sélecteur")
        # Liens de pagination uniquement (les liens A-Z ont un paramètre alphasort)
        links = [
            a.get("href")
            for a in first_row.select("a[href*='page=']")
            if "alphasort" not in a.get("href", "")
        ]
        if not links:
            raise RuntimeError("Pagination introuvable : vérifier le sélecteur")
        pages = {int(re.search(r"page=(\d+)", href).group(1)): href for href in links}
        max_page = max(pages)
        last_link = urljoin(VGCHARTZ_HOME_PAGE_URL, pages[max_page])
        template = re.sub(r"page=\d+", "page={page}", last_link)
        return template, max_page

    def extract_console(td) -> str | None:
        img = td.find("img")
        if img is None:
            return None
        alt = (img.get("alt") or "").strip()
        if alt:
            return alt
        stem = Path((img.get("src") or "").split("?")[0]).stem
        return re.sub(r"_[a-z]$", "", stem) or None

    def extract_title(td) -> tuple[str | None, str | None, str | None]:
        a = td.find("a", href=re.compile(r"/game/"))
        if a is None:
            return td.get_text(" ", strip=True) or None, None, None
        url = urljoin(VGCHARTZ_HOME_PAGE_URL, a.get("href"))
        m = re.search(r"/game/(\d+)", url)
        return a.get_text(" ", strip=True), url, (m.group(1) if m else None)

    def parse_page(soup: BeautifulSoup, page_num: int) -> tuple[list[dict], int]:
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
            row["Game"], row["Game URL"], row["Game ID"] = extract_title(tds[2])
            row["Console"] = extract_console(tds[3])
            row["Page"] = page_num
            rows.append(row)
        return rows, rejected

    def scrape_page(client: httpx.Client, template: str, page_num: int) -> tuple[list[dict], int]:
        time.sleep(random.uniform(0.5, 1.5))
        soup = fetch_soup(client, template.format(page=page_num))
        if soup is None:
            raise RuntimeError(f"Page {page_num} : échec du téléchargement")
        rows, rejected = parse_page(soup, page_num)
        if not rows:
            raise RuntimeError(f"Page {page_num} : aucune ligne extraite")
        return rows, rejected

    def build_dataframe(rows: list[dict]) -> pd.DataFrame:
        df = pd.DataFrame(rows)
        if df.empty:
            return df
        df["Pos"] = df["Pos"].astype(int)
        return df.sort_values("Pos").reset_index(drop=True)

    def scrape_pages(
        client: httpx.Client, template: str, pages: list[int]
    ) -> tuple[list[dict], list[int]]:
        all_rows: list[dict] = []
        failed: list[int] = []
        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
            futures = {executor.submit(scrape_page, client, template, p): p for p in pages}
            for i, future in enumerate(as_completed(futures), 1):
                page = futures[future]
                try:
                    rows, rejected = future.result()
                    all_rows.extend(rows)
                    if rejected:
                        print(f"Page {page} : {rejected} ligne(s) rejetée(s)")
                except Exception as e:
                    failed.append(page)
                    print(f"Erreur : {e}")
                if i % 50 == 0:
                    print(f"{i}/{len(pages)} pages traitées")
        return all_rows, sorted(failed)

    def scrape_vgchartz() -> tuple[pd.DataFrame, list[int]]:
        with httpx.Client(
            headers=HEADERS, timeout=CONFIG.vgchartz.timeout_seconds, follow_redirects=True
        ) as client:
            template, max_page = get_pagination(client)
            if max_pages is not None:
                max_page = min(max_page, max_pages)
            print(f"{max_page} pages à traiter")

            all_rows, failed = scrape_pages(client, template, list(range(1, max_page + 1)))
            if failed:  # 2e passe : on ne relance que les pages en échec
                print(f"Nouvelle tentative pour {len(failed)} page(s)")
                rows, failed = scrape_pages(client, template, failed)
                all_rows.extend(rows)

        print(f"Terminé. Pages en échec : {failed or 'aucune'}")
        df = build_dataframe(all_rows)
        if not df.empty:
            df = df.drop_duplicates(subset="Pos").reset_index(drop=True)
        return df, failed

    df, failed = scrape_vgchartz()
    if failed:
        print(f"ATTENTION : collecte VGChartz INCOMPLÈTE ({len(failed)} page(s) manquante(s))")
    return df


def fetch_rawg_api(data_dir: Path, max_pages: int | None = None) -> pd.DataFrame:
    api_key = rawg_api_key()  # from the RAWG_API_KEY environment variable, never from a file

    def request_rawg_api(params: dict) -> dict | None:
        query_params = {"key": api_key, **params}
        for attempt in range(MAX_RETRIES):
            try:
                response = requests.get(
                    RAWG_URL, params=query_params, timeout=CONFIG.rawg.timeout_seconds
                )
                if 400 <= response.status_code < 500 and response.status_code != 429:
                    print(f"HTTP {response.status_code} (abandon) : page {params.get('page')}")
                    return None
                response.raise_for_status()
                return response.json()
            except requests.RequestException as e:
                wait = 5 * (attempt + 1)
                print(f"Tentative {attempt + 1}/{MAX_RETRIES} échouée ({e}) -> pause {wait}s")
                time.sleep(wait)
        return None

    all_games: list[dict] = []
    page = 1
    complete = False
    while max_pages is None or page <= max_pages:
        data = request_rawg_api({"page_size": PAGE_SIZE, "page": page})
        if data is None:
            print(f"Arrêt de la collecte à la page {page}")
            break

        results = data.get("results") or []
        all_games.extend(results)

        if not results or data.get("next") is None:
            complete = True
            break
        if page % 50 == 0:
            print(f"{page} pages traitées, {len(all_games)} jeux")
        page += 1
        time.sleep(0.5)

    status = "complète" if complete else "INCOMPLÈTE"
    print(f"Collecte {status} : {len(all_games)} jeux")

    df = pd.DataFrame(all_games)
    if not df.empty:
        df = df.drop_duplicates(subset="id").reset_index(drop=True)
    return df


if __name__ == "__main__":
    out_dir = DATA_DIR / "frozen"
    out_dir.mkdir(parents=True, exist_ok=True)
    df = fetch_video_games_sales(out_dir)
    df.to_json(out_dir / "vgchartz.json", orient="records", force_ascii=False, indent=2)
