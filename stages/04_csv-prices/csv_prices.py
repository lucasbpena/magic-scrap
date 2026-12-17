"""Search every card of an EDHREC CSV export on the LGS shops and write a priced CSV.

Run from the workspace root with:
    uv run stages/04_csv-prices/csv_prices.py edh-sidar.csv

The shops are scraped at the same time, one thread and browser per shop with the shop's own rate limit
(`STORES` in `_shared/scraper.py`), in English first and then in Portuguese. Each shop is checkpointed
after every card to `output/<csv-stem>.<store>.json`, so an interrupted run resumes safely: cards that
are `error` or `blocked`, or were not found before their Portuguese name was tried, are searched again.

Card fields (type line, mana cost in Scryfall notation, oracle text, image URL...) come from the local
card DB built by `_shared/scryfall.py`.

Output: `output/<csv-stem>-prices.csv` = the input columns plus, per shop,
`<store>_status, <store>_price, <store>_stock, <store>_url`, and the overall
`best_price, best_store, best_url` (cheapest in-stock listing across shops).
"""

import argparse
import csv
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from _shared import pt_names, scryfall  # noqa: E402
from _shared.scraper import STORES, front_face, needs_search, scrape_stores  # noqa: E402

STAGE_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = STAGE_DIR / "output"


def parse_price(text: str) -> float | None:
    """Parse a LigaMagic price string such as 'R$ 1.234,56' into a float."""
    match = re.search(r"\d[\d.]*,\d{2}|\d+", text or "")
    if not match:
        return None
    return float(match.group(0).replace(".", "").replace(",", "."))


def read_cards(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def cache_path(csv_path: Path, store_key: str) -> Path:
    return OUTPUT_DIR / f"{csv_path.stem}.{store_key}.json"


def card_key(card: dict[str, str]) -> str:
    return card.get("scryfall_url") or card.get("slug") or card["name"]


def scrape(cards: list[dict[str, str]], csv_path: Path, store_keys: list[str], headless: bool, delay: float | None) -> bool:
    """Search the cards on every shop in parallel. Returns False if a shop's thread died."""
    looked_up = pt_names.lookup(c["name"] for c in cards if not c.get("name_pt"))
    jobs_cards = [
        {
            "name": front_face(c["name"]),
            "name_pt": front_face(c.get("name_pt") or looked_up.get(c["name"], "")),
            "full_name": c["name"],
            "key": card_key(c),
        }
        for c in cards
    ]
    caches: dict[str, dict[str, Any]] = {}
    jobs: dict[str, list[dict[str, str]]] = {}
    for key in store_keys:
        path = cache_path(csv_path, key)
        caches[key] = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        jobs[key] = [c for c in jobs_cards if needs_search(caches[key].get(c["key"]), c["name"], c["name_pt"])]
        print(f"[{STORES[key]['label']}] {len(jobs[key])} of {len(cards)} cards to search", flush=True)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    def save(key: str, card: dict[str, str], result: dict[str, Any]) -> None:
        caches[key][card["key"]] = {**result, "name": card["full_name"]}
        cache_path(csv_path, key).write_text(json.dumps(caches[key], ensure_ascii=False, indent=2), encoding="utf-8")

    return not scrape_stores(jobs, save, headless=headless, delay=delay)


def summarize(result: dict[str, Any] | None) -> dict[str, Any]:
    """Cheapest in-stock printing of one shop result."""
    if not result:
        return {"status": "not_searched", "price": None, "stock": 0, "url": ""}
    in_stock = [
        (price, p["stock"])
        for p in result.get("printings", [])
        if p.get("stock") and (price := parse_price(p.get("price", ""))) is not None
    ]
    return {
        "status": result.get("status", ""),
        "price": min(price for price, _ in in_stock) if in_stock else None,
        "stock": sum(stock for _, stock in in_stock),
        "url": result.get("url", "") if result.get("status") in {"in_stock", "out_of_stock"} else "",
    }


SCRYFALL_FIELDS = (
    "type_line", "cmc", "mana_cost", "color_identity", "produced_mana",
    "oracle_text", "power", "toughness", "rarity", "scryfall_id", "image_url",
)


def _scryfall_fields(row: Any) -> dict[str, str]:
    """Flatten a card DB row: Scryfall notation kept ({2}{W}, {T}); mana_cost is the front face for DFCs."""
    return {
        "type_line": row["type_line"] or "",
        "cmc": "" if row["cmc"] is None else str(float(row["cmc"])),
        "mana_cost": row["mana_cost"] or "",
        # Alphabetical, as Scryfall's arrays (and earlier runs of this stage) list them.
        "color_identity": "".join(sorted(row["color_identity"] or "")),
        "produced_mana": "".join(sorted(row["produced_mana"] or "")),
        "oracle_text": row["oracle_text"] or "",
        "power": row["power"] or "",
        "toughness": row["toughness"] or "",
        "rarity": row["rarity"] or "",
        "scryfall_id": row["id"],
        "image_url": scryfall.image_url(row, 0, "normal"),
    }


def fetch_scryfall(cards: list[dict[str, str]]) -> dict[str, dict[str, str]]:
    """Card name -> SCRYFALL_FIELDS from the local card DB (`data/scryfall.sqlite`).

    Cards missing from the DB are fetched from the Scryfall API and stored in full; run
    `uv run _shared/scryfall.py sync` once to load every card from the bulk file instead.
    """
    conn = scryfall.connect()
    try:
        rows = scryfall.resolve_names(conn, [c["name"] for c in cards])
    except OSError as exc:
        print(f"Scryfall lookup failed ({exc}); card fields left blank for some cards", file=sys.stderr)
        rows = {}
    finally:
        conn.close()
    return {name: _scryfall_fields(row) for name, row in rows.items()}


def build_csv(cards: list[dict[str, str]], csv_path: Path, store_keys: list[str]) -> Path:
    caches = {
        key: json.loads(p.read_text(encoding="utf-8")) if (p := cache_path(csv_path, key)).exists() else {}
        for key in store_keys
    }
    card_fields = fetch_scryfall(cards)
    base_fields = list(cards[0].keys()) if cards else []
    store_fields = [f"{key}_{col}" for key in store_keys for col in ("status", "price", "stock", "url")]
    fields = base_fields + list(SCRYFALL_FIELDS) + ["best_price", "best_store", "best_url"] + store_fields

    out = OUTPUT_DIR / f"{csv_path.stem}-prices.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    found = 0
    with out.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        for card in cards:
            row: dict[str, Any] = dict(card)
            row.update(card_fields.get(card["name"].strip(), dict.fromkeys(SCRYFALL_FIELDS, "")))
            best: tuple[float, str, str] | None = None
            for key in store_keys:
                info = summarize(caches[key].get(card_key(card)))
                for col, value in info.items():
                    row[f"{key}_{col}"] = "" if value is None else value
                if info["price"] is not None and (best is None or info["price"] < best[0]):
                    best = (info["price"], STORES[key]["label"], info["url"])
            if best:
                found += 1
                row["best_price"], row["best_store"], row["best_url"] = best
            writer.writerow(row)
    print(f"Wrote {out} ({found}/{len(cards)} cards with an in-stock price)")
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description="Price every card of an EDHREC CSV on the LGS shops.")
    parser.add_argument("csv", type=Path, help="EDHREC CSV export (e.g. edh-sidar.csv)")
    parser.add_argument("--stores", nargs="+", choices=STORES, default=list(STORES), help="Shops to scrape (default: all)")
    parser.add_argument("--build-only", action="store_true", help="Skip scraping; merge existing caches into the CSV")
    parser.add_argument("--limit", type=int, default=0, help="Only process the first N cards (for testing)")
    parser.add_argument("--delay", type=float, default=None, help="Seconds between searches on every shop (default: each shop's own rate limit)")
    parser.add_argument("--headed", action="store_true", help="Show the browser window")
    args = parser.parse_args()

    csv_path = args.csv if args.csv.is_absolute() else Path.cwd() / args.csv
    if not csv_path.exists():
        print(f"Missing input CSV: {csv_path}", file=sys.stderr)
        return 1
    cards = read_cards(csv_path)
    if args.limit:
        cards = cards[: args.limit]

    ok = args.build_only or scrape(cards, csv_path, args.stores, headless=not args.headed, delay=args.delay)

    # Always merge every shop that has a cache, not just the ones scraped now.
    build_csv(cards, csv_path, list(STORES))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
