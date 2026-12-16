"""Search the archived Knights deck on UG CardShop and Vault of Cards.

Run from the workspace root with:
    uv run stages/01_batch-search/batch_search.py

Results are checkpointed after every card to `output/market_search_results.json`,
so an interrupted run can be resumed safely.
"""

import json
import re
import sys
import time
from pathlib import Path
from urllib.parse import unquote, urlparse

from camoufox.sync_api import Camoufox

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from _shared.scraper import STORES, search_store


VAULT = Path("/home/lucas/GoogleDrive/Obsidian")
SOURCE_NOTE = VAULT / "_Archive/Daily/26-06-07.md"
STAGE_DIR = Path(__file__).resolve().parent
OUTPUT = STAGE_DIR / "output/market_search_results.json"
PT_NAMES = ROOT / "_shared/card_names_pt.json"
STORE_KEYS = ("ugcardshop", "vault")


def read_cards() -> list[dict[str, str]]:
    text = SOURCE_NOTE.read_text(encoding="utf-8")
    section = text.split("#magic Baralho knights", 1)[1]
    links = re.findall(r"https?://[^\s)<>]+", section)
    links = list(dict.fromkeys(url for url in links if "scryfall.com/card/" in url))
    cards = []
    for url in links:
        slug = unquote(urlparse(url).path.rstrip("/").split("/")[-1])
        query = " ".join(word.capitalize() for word in slug.replace(":", " ").split("-"))
        cards.append({"query": query, "source": url})
    return cards


def read_pt_names() -> dict[str, str]:
    if not PT_NAMES.exists():
        return {}
    return {row["query"]: row["portuguese"] for row in json.loads(PT_NAMES.read_text())}


def main() -> None:
    cards = read_cards()
    alternates = read_pt_names()
    previous = json.loads(OUTPUT.read_text()) if OUTPUT.exists() else {}
    timeout_ms = 60000
    with Camoufox(headless=True) as browser:
        page = browser.new_page()
        page.set_default_timeout(timeout_ms)
        for index, card in enumerate(cards, start=1):
            row = previous.get(card["source"], {"query": card["query"], "source": card["source"], "stores": {}})
            for key in STORE_KEYS:
                old = row["stores"].get(key)
                if old and old.get("status") not in {"error", "blocked"}:
                    continue
                row["stores"][key] = search_store(
                    page,
                    key,
                    card["query"],
                    alternates.get(card["query"], ""),
                    timeout_ms,
                )
                previous[card["source"]] = row
                OUTPUT.parent.mkdir(parents=True, exist_ok=True)
                OUTPUT.write_text(json.dumps(previous, ensure_ascii=False, indent=2), encoding="utf-8")
                time.sleep(2)
            previous[card["source"]] = row
            OUTPUT.write_text(json.dumps(previous, ensure_ascii=False, indent=2), encoding="utf-8")
            status = " / ".join(f"{key}:{row['stores'][key]['status']}" for key in STORE_KEYS)
            print(f"{index}/{len(cards)} {card['query']}: {status}", flush=True)


if __name__ == "__main__":
    main()
