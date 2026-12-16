"""Build the Obsidian comparison table from the three shop result files.

Run from the workspace root with:
    uv run stages/03_publish-note/update_note.py
"""

import json
import re
from pathlib import Path
from decimal import Decimal
from urllib.parse import unquote, urlparse


ROOT = Path(__file__).resolve().parents[2]
VAULT = Path("/home/lucas/GoogleDrive/Obsidian")
SOURCE_NOTE = VAULT / "_Archive/Daily/26-06-07.md"
NOTE = VAULT / "0 Journal/Media/Baralhos Knights.md"
DAYTRADE = ROOT / "stages/01_batch-search/output/daytrade_results.json"
DAYTRADE_PT = ROOT / "stages/02_daytrade-fallback/output/daytrade_fallback_results.json"
OTHER_STORES = ROOT / "stages/01_batch-search/output/market_search_results.json"
STORE_KEYS = ("daytrade", "ugcardshop", "vault")
LABELS = {"daytrade": "DayTradeMagic", "ugcardshop": "UG CardShop", "vault": "Vault of Cards"}


def card_slug(url: str) -> str:
    return unquote(urlparse(url).path.rstrip("/").split("/")[-1])


def price_value(raw: str) -> Decimal | None:
    # Detail rows can show list and discounted prices on separate lines; use the
    # final amount, which is the actual checkout price shown by the shop.
    amounts = re.findall(r"(?:R\$\s*)?(\d[\d.]*,\d{2})", raw or "")
    if not amounts:
        return None
    return Decimal(amounts[-1].replace(".", "").replace(",", "."))


def money(value: Decimal) -> str:
    return f"R$ {value:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def summarize(result: dict) -> dict:
    printings = result.get("printings", [])
    available = []
    total_stock = 0
    for printing in printings:
        stock = int(printing.get("stock") or 0)
        price = price_value(printing.get("price", ""))
        if stock > 0 and price is not None:
            available.append((price, stock, printing.get("quality", "")))
            total_stock += stock
    return {
        "status": result.get("status", "not_found"),
        "url": result.get("url", ""),
        "best": min((p for p, _, _ in available), default=None),
        "quality": ", ".join(sorted({q for p, _, q in available if p == min((x for x, _, _ in available), default=None) and q})),
        "stock": total_stock,
        "printings": len(available),
    }


def main() -> None:
    source_text = SOURCE_NOTE.read_text(encoding="utf-8").split("#magic Baralho knights", 1)[1]
    source_urls = list(dict.fromkeys(re.findall(r"https?://[^\s)<>]+", source_text)))
    source_urls = [u for u in source_urls if "scryfall.com/card/" in u]
    cards = []
    for url in source_urls:
        slug = card_slug(url)
        name = " ".join(part.capitalize() for part in slug.replace(":", " ").split("-"))
        cards.append({"name": name, "source": url})

    daytrade_rows = json.loads(DAYTRADE.read_text(encoding="utf-8"))
    daytrade = {row["source"]: row for row in daytrade_rows}
    daytrade_pt = json.loads(DAYTRADE_PT.read_text(encoding="utf-8")) if DAYTRADE_PT.exists() else {}
    other = json.loads(OTHER_STORES.read_text(encoding="utf-8"))

    store_summaries: dict[str, dict] = {key: {} for key in STORE_KEYS}
    combined_prices: list[Decimal] = []
    combined_count = 0
    generated_rows = []
    mixed_rows = []

    for card in cards:
        key = card_slug(card["source"])
        q = card["name"]
        dt_row = daytrade.get(card["source"], {})
        pt_row = daytrade_pt.get(card["source"], {})
        dt_printings = [
            {
                "stock": e.get("stock", 0),
                "price": e.get("price", ""),
                "quality": e.get("quality", ""),
            }
            for e in dt_row.get("editions", [])
        ]
        if not dt_printings:
            dt_printings = [
                {"stock": p.get("stock", 0), "price": p.get("price", ""), "quality": p.get("quality", "")}
                for p in pt_row.get("printings", [])
            ]
        dt_url = dt_row.get("url", "") or pt_row.get("url", "")
        dt_result = {
            "status": "in_stock" if any(int(e["stock"] or 0) > 0 and price_value(e["price"]) is not None for e in dt_printings)
            else "out_of_stock" if dt_printings or pt_row.get("status") == "out_of_stock"
            else pt_row.get("status") if pt_row.get("status") in {"blocked", "error"}
            else "not_found",
            "url": dt_url,
            "printings": dt_printings,
        }
        data = {
            "daytrade": summarize(dt_result),
            "ugcardshop": summarize(other.get(card["source"], {}).get("stores", {}).get("ugcardshop", {})),
            "vault": summarize(other.get(card["source"], {}).get("stores", {}).get("vault", {})),
        }

        all_prices = [data[k]["best"] for k in STORE_KEYS if data[k]["best"] is not None]
        if all_prices:
            combined_count += 1
            lowest = min((data[k]["best"], k) for k in STORE_KEYS if data[k]["best"] is not None)
            combined_prices.append(lowest[0])
            mix = data[lowest[1]]
            card_link = f"[{q}]({card['source']})"
            store_label = LABELS[lowest[1]]
            price_link = f"[{money(lowest[0])}]({mix['url']})" if mix["url"] else money(lowest[0])
            mixed_rows.append((lowest[0], f"| {card_link} | {store_label} | {price_link} | {mix['stock']} |"))

        cells = [f"[{q}]({card['source']})"]
        for store_key in STORE_KEYS:
            summary = data[store_key]
            store_summaries[store_key][key] = summary
            if summary["best"] is not None:
                label = f"{money(summary['best'])} · {summary['stock']} copies"
                if summary["quality"]:
                    label += f" · {summary['quality']}"
                if summary["printings"] > 1:
                    label += f" · {summary['printings']} printings"
                cell = f"[{label}]({summary['url']})" if summary["url"] else label
            elif summary["status"] == "out_of_stock":
                cell = "Out of stock"
            elif summary["status"] in {"blocked", "error"}:
                cell = "Search error"
            else:
                cell = "No listing"
            cells.append(cell)
        generated_rows.append("| " + " | ".join(cells) + " |")

    total_rows = []
    for store_key in STORE_KEYS:
        available = [
            store_summaries[store_key][card_slug(card["source"])]
            for card in cards
            if store_summaries[store_key][card_slug(card["source"])]["best"] is not None
        ]
        subtotal = sum(row["best"] for row in available)
        total_rows.append(
            f"| {LABELS[store_key]} | {money(subtotal)} | {len(available)}/{len(cards)} | {len(cards) - len(available)} |"
        )
    mixed_total = sum(combined_prices)
    total_rows.append(f"| Lowest-price mix across stores | {money(mixed_total)} | {combined_count}/{len(cards)} | {len(cards) - combined_count} |")
    mixed_rows.sort(key=lambda row: row[0], reverse=True)

    body = "\n".join(
        [
            f"Prices and stock checked on 2026-12-15. This compares the {len(cards)} unique card links in the Magic section of [[_Archive/Daily/26-06-07]]. Searches used English names, with Portuguese Scryfall names as fallbacks where available. The source has no copy counts, so totals assume one copy of each listed card. Per-store totals cover only cards currently in stock at that store; the mixed total uses the cheapest in-stock shop for each card.",
            "",
            "## Deck cost (one copy of each listed card)",
            "",
            "Subtotals use the lowest available printing price for each card at that shop, regardless of condition; cells show the condition for the displayed price when the store provides it. The mixed total combines shops and excludes cards with no in-stock listing.",
            "",
            "| Store | Available-card subtotal | Cards in stock | Unavailable |",
            "|---|---:|---:|---:|",
            *total_rows,
            "",
            "## Lowest-price mix (most costly first)",
            "",
            "Each card links to its Scryfall page; the price links to the shop with the lowest in-stock printing. Sorted from highest to lowest price. Cards with no in-stock listing at any shop are omitted.",
            "",
            "| Card | Lowest-price shop | Price | Copies in stock |",
            "|---|---|---:|---:|",
            *(row for _, row in mixed_rows),
            "",
            "## Card availability",
            "",
            "Each card has one row. Store cells link to the matching product page and show the lowest in-stock price and combined copy count across available printings.",
            "",
            "| Card | DayTradeMagic | UG CardShop | Vault of Cards |",
            "|---|---|---|---|",
            *generated_rows,
        ]
    )

    note_text = NOTE.read_text(encoding="utf-8")
    start = note_text.find("# Baralhos Knights")
    if start < 0:
        raise SystemExit(f"Heading not found in {NOTE}")
    NOTE.write_text(note_text[:start] + "# Baralhos Knights\n\n" + body + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
