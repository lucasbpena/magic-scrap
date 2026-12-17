"""Search the archived Knights deck on every shop, in English and then in Portuguese.

Run from the workspace root with:
    uv run stages/01_batch-search/batch_search.py

The shops are scraped at the same time, one thread and browser per shop with the shop's own rate
limit (`STORES` in `_shared/scraper.py`). Results are checkpointed after every card to
`output/market_search_results.json`, so an interrupted run can be resumed safely.
"""

import json
import re
import sys
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from _shared import pt_names, scryfall  # noqa: E402
from _shared.scraper import STORES, front_face, needs_search, scrape_stores  # noqa: E402


VAULT = Path("/home/lucas/GoogleDrive/Obsidian")
SOURCE_NOTE = VAULT / "_Archive/Daily/26-06-07.md"
OUTPUT = Path(__file__).resolve().parent / "output/market_search_results.json"


def card_names(urls: list[str]) -> dict[str, str]:
    """Scryfall card URL -> English name, from the card DB; the URL slug when Scryfall is unreachable."""
    parts = {url: [unquote(p) for p in urlparse(url).path.strip("/").split("/")] for url in urls}
    prints = {url: (p[1], p[2]) for url, p in parts.items() if len(p) >= 4}
    conn = scryfall.connect()
    try:
        rows = scryfall.resolve_prints(conn, prints.values())
    except OSError as exc:
        print(f"Scryfall lookup failed ({exc}); using names from the URLs", file=sys.stderr)
        rows = {}
    finally:
        conn.close()
    by_print = {(s.lower(), n.lower()): row["name"] for (s, n), row in rows.items()}
    names = {}
    for url in urls:
        slug_name = " ".join(word.capitalize() for word in parts[url][-1].replace(":", " ").split("-"))
        set_code, number = prints.get(url, ("", ""))
        names[url] = by_print.get((set_code.lower(), number.lower()), slug_name)
    return names


def read_cards() -> list[dict[str, str]]:
    text = SOURCE_NOTE.read_text(encoding="utf-8")
    section = text.split("#magic Baralho knights", 1)[1]
    links = re.findall(r"https?://[^\s)<>]+", section)
    urls = list(dict.fromkeys(url for url in links if "scryfall.com/card/" in url))
    names = card_names(urls)
    portuguese = pt_names.lookup(names.values())
    return [
        {"name": front_face(names[url]), "name_pt": front_face(portuguese.get(names[url], "")), "source": url}
        for url in urls
    ]


def main() -> int:
    cards = read_cards()
    rows: dict[str, Any] = json.loads(OUTPUT.read_text(encoding="utf-8")) if OUTPUT.exists() else {}
    jobs = {
        key: [c for c in cards if needs_search(rows.get(c["source"], {}).get("stores", {}).get(key), c["name"], c["name_pt"])]
        for key in STORES
    }
    for key, todo in jobs.items():
        print(f"[{STORES[key]['label']}] {len(todo)} of {len(cards)} cards to search", flush=True)
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)

    def save(key: str, card: dict[str, str], result: dict[str, Any]) -> None:
        row = rows.setdefault(card["source"], {"query": card["name"], "source": card["source"], "stores": {}})
        row["stores"][key] = result
        OUTPUT.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")

    return 1 if scrape_stores(jobs, save) else 0


if __name__ == "__main__":
    sys.exit(main())
