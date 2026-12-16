"""Bridges to the scraping pipeline: LGS prices from Stage 04 and deck CSVs from the workspace."""

from __future__ import annotations

import csv
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from _shared import scryfall

ROOT = scryfall.ROOT
PRICE_GLOBS = ("stages/04_csv-prices/output/*-prices.csv",)
CSV_GLOBS = ("*.csv", "stages/*/output/*.csv")
QTY_COLUMNS = ("count", "copies", "qty", "quantity")


def load_lgs_prices() -> dict[str, dict[str, Any]]:
    """Name key -> cheapest in-stock LGS listing (R$) from Stage 04's priced CSVs; newest file wins."""
    files = sorted((p for g in PRICE_GLOBS for p in ROOT.glob(g)), key=lambda p: p.stat().st_mtime)
    prices: dict[str, dict[str, Any]] = {}
    for path in files:
        checked = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).date().isoformat()
        with path.open(encoding="utf-8", newline="") as fh:
            for row in csv.DictReader(fh):
                try:
                    price = float(row.get("best_price") or "")
                except ValueError:
                    continue
                info = {
                    "price": price,
                    "store": row.get("best_store", ""),
                    "url": row.get("best_url", ""),
                    "checked": checked,
                    "file": str(path.relative_to(ROOT)),
                }
                prices[scryfall.name_key(row["name"])] = info
                prices.setdefault(scryfall.name_key(row["name"].split(" // ", 1)[0]), info)
    return prices


def list_csvs() -> list[dict[str, Any]]:
    """CSV files in the workspace that have a `name` column (EDHREC exports, budget decks, ...)."""
    out = []
    for path in sorted({p for g in CSV_GLOBS for p in ROOT.glob(g)}):
        try:
            with path.open(encoding="utf-8", newline="") as fh:
                reader = csv.DictReader(fh)
                if "name" not in (reader.fieldnames or []):
                    continue
                rows = list(reader)
        except (OSError, UnicodeDecodeError, csv.Error):
            continue
        qty_col = next((c for c in QTY_COLUMNS if c in (reader.fieldnames or [])), None)
        total = sum(int(float(r.get(qty_col) or 1)) for r in rows) if qty_col else len(rows)
        out.append({"path": str(path.relative_to(ROOT)), "rows": len(rows), "cards": total})
    return out


def csv_items(rel_path: str) -> list[dict[str, Any]]:
    """Decklist items from a workspace CSV (commander from `sections`/`source` = Commander)."""
    path = (ROOT / rel_path).resolve()
    if ROOT not in path.parents or path.suffix.lower() != ".csv" or not path.exists():
        raise FileNotFoundError(rel_path)
    items = []
    with path.open(encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        qty_col = next((c for c in QTY_COLUMNS if c in (reader.fieldnames or [])), None)
        for row in reader:
            name = (row.get("name") or "").strip()
            if not name:
                continue
            tags = f"{row.get('sections', '')};{row.get('source', '')}".lower()
            board = "commander" if "commander" in [t.strip() for t in tags.replace(",", ";").split(";")] else "main"
            try:
                qty = int(float(row.get(qty_col) or 1)) if qty_col else 1
            except ValueError:
                qty = 1
            items.append({"qty": max(qty, 1), "name": name, "set": "", "number": "", "board": board, "category": ""})
    return items


def brl(value: float) -> str:
    return f"R$ {value:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def deck_bookmark_groups(deck: dict[str, Any], include_maybe: bool = False, scryfall_fallback: bool = True) -> tuple[dict[str, list[dict[str, Any]]], float]:
    """Bookmark folders for a deck's shopping list, in `_shared/bookmarks.py` row format.

    One folder per LGS store (cheapest in-stock listing from Stage 04), cards ranked by price, most
    expensive first, with the running total; cards no shop has in stock go to a Scryfall folder.
    Basic lands are left out. Returns (folders, total R$).
    """
    boards = ("commander", "main", "maybe") if include_maybe else ("commander", "main")
    entries = [
        e for e in deck["entries"]
        if e["card"] and e["board"] in boards and not e["card"]["type_line"].startswith("Basic")
    ]
    label = lambda e: (f"{e['qty']}x " if e["qty"] > 1 else "") + e["name"] + (" (maybe)" if e["board"] == "maybe" else "")  # noqa: E731
    shop = sorted((e for e in entries if e["card"].get("lgs")), key=lambda e: (-e["card"]["lgs"]["price"] * e["qty"], e["name"]))
    groups: dict[str, list[dict[str, Any]]] = {}
    total = 0.0
    for rank, e in enumerate(shop, start=1):
        lgs = e["card"]["lgs"]
        total += lgs["price"] * e["qty"]
        groups.setdefault(lgs["store"] or "Other", []).append(
            {"rank": rank, "name": label(e), "best_price": lgs["price"] * e["qty"], "accumulated_price": total,
             "best_store": lgs["store"], "url": lgs["url"]}
        )
    groups = dict(sorted(groups.items(), key=lambda kv: -len(kv[1])))
    if scryfall_fallback:
        missing = [e for e in entries if not e["card"].get("lgs") and e["card"].get("scryfall_uri")]
        if missing:
            groups["Not in stock - Scryfall"] = [
                {"name": label(e), "best_store": "Scryfall", "url": e["card"]["scryfall_uri"]}
                for e in sorted(missing, key=lambda e: e["name"])
            ]
    return groups, total

