import argparse
import json
import re
import sys
import unicodedata
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urljoin

from camoufox.sync_api import Camoufox


STORES = {
    "daytrade": {
        "label": "DayTradeMagic",
        "home": "https://www.daytrademagic.com.br/?view=ecom/home",
    },
    "ugcardshop": {
        "label": "UG CardShop",
        "home": "https://www.ugcardshop.com.br/?view=ecom/home",
        "search": "https://www.ugcardshop.com.br/?view=ecom/itens&id=312903&searchExactMatch=&busca={query}&x=0&y=0",
    },
    "vault": {
        "label": "Vault of Cards",
        "home": "https://www.vaultofcards.com.br/?view=ecom/home",
        "search": "https://www.vaultofcards.com.br/?view=ecom/itens&id=45050&searchExactMatch=&busca={query}&btnEnviar=1",
    },
}


def normalize_name(value: str) -> str:
    value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    value = re.sub(r"\([^)]*\)|\[#?\d+\]", " ", value)
    return " ".join(re.sub(r"[^a-z0-9]+", " ", value.lower()).split())


def _text(locator: Any) -> str:
    try:
        return locator.first.inner_text().strip() if locator.count() else ""
    except Exception:
        return ""


def extract_printings(page: Any) -> list[dict[str, Any]]:
    """Read the stock/price rows on a LigaMagic product detail page."""
    printings: list[dict[str, Any]] = []
    rows = page.locator("#product--list .table-cards-row")
    for i in range(rows.count()):
        row = rows.nth(i)
        cells = row.locator(".table-cards-body-cell")
        values = [_text(cells.nth(j)) if j < cells.count() else "" for j in range(6)]
        if len(values) < 6:
            continue
        img = row.locator(".icones-foto-edicao img")
        edition = (img.first.get_attribute("title") if img.count() else "") or values[0]
        stock_match = re.search(r"(\d+)\s*unid", values[4], re.I)
        stock = int(stock_match.group(1)) if stock_match else 0
        printings.append(
            {
                "edition": edition,
                "stock": stock,
                "price": values[5],
                "language": values[1],
                "quality": values[2],
            }
        )
    return printings


def extract_search_cards(page: Any) -> list[dict[str, str]]:
    """Extract candidate cards from the shop's search results page."""
    cards: list[dict[str, str]] = []
    for selector in (".card-item", ".item"):
        items = page.locator(selector)
        if not items.count():
            continue
        for i in range(items.count()):
            item = items.nth(i)
            name_loc = item.locator(".card-desc .title a, .nome a, .nome")
            link_loc = item.locator('a[href*="view=ecom/item"]')
            name = _text(name_loc)
            href = link_loc.first.get_attribute("href") if link_loc.count() else ""
            if name and href:
                cards.append({"name": name, "url": urljoin(page.url, href)})
        if cards:
            break
    return cards


def _search_on_page(page: Any, store: dict[str, str], card_name: str, timeout_ms: int) -> None:
    nav_timeout = min(timeout_ms, 30000)
    if "search" in store:
        search_url = store["search"].format(query=urlencode({"q": card_name})[2:])
        page.goto(search_url, wait_until="domcontentloaded", timeout=nav_timeout)
    else:
        page.goto(store["home"], wait_until="domcontentloaded", timeout=nav_timeout)
        search = page.locator("#fSearch")
        search.wait_for(state="visible", timeout=min(timeout_ms, 15000))
        search.fill(card_name)
        with page.expect_navigation(wait_until="domcontentloaded", timeout=nav_timeout):
            search.press("Enter")
    # Search results and product rows are server rendered; a short settle is
    # enough, while waiting for all analytics requests can add several seconds.
    page.wait_for_timeout(350)


def search_store(page: Any, store_key: str, card_name: str, alternate_name: str = "", timeout_ms: int = 60000) -> dict[str, Any]:
    store = STORES[store_key]
    result: dict[str, Any] = {
        "store": store["label"],
        "status": "not_found",
        "query": card_name,
        "url": "",
        "printings": [],
        "error": "",
    }

    for query in dict.fromkeys(q for q in (card_name, alternate_name) if q):
        try:
            _search_on_page(page, store, query, timeout_ms)
            result["query"] = query
            result["url"] = page.url
            title = _text(page.locator(".nome_en_cards")) or page.title()
            if "just a moment" in title.lower():
                # Cloudflare's browser check can finish shortly after the first
                # document load; avoid mistaking its interstitial for no results.
                for _ in range(15):
                    page.wait_for_timeout(1000)
                    title = page.title()
                    if "just a moment" not in title.lower():
                        break
            if "just a moment" in title.lower() or "access denied" in title.lower():
                result["status"] = "blocked"
                result["error"] = title
                continue

            # DayTradeMagic often redirects an exact match directly to its card page.
            printings = extract_printings(page)
            if printings:
                result["printings"] = printings
                result["status"] = "in_stock" if any(p["stock"] for p in printings) else "out_of_stock"
                return result

            wanted = normalize_name(query)
            candidates = extract_search_cards(page)
            exact = [c for c in candidates if normalize_name(c["name"]) == wanted]
            # Ignore similar-name hits; they can be different cards or products.
            for candidate in exact:
                page.goto(candidate["url"], wait_until="domcontentloaded", timeout=timeout_ms)
                result["url"] = page.url
                printings = extract_printings(page)
                if printings:
                    result["printings"] = printings
                    result["status"] = "in_stock" if any(p["stock"] for p in printings) else "out_of_stock"
                    return result

            if candidates:
                # Search result cards may have stock and price rendered by the shop's
                # digit sprites. The matching card page is the reliable stock source.
                result["status"] = "not_found"
        except Exception as exc:
            result["error"] = str(exc)[:240]
            result["status"] = "error"

    return result


def search_card(
    card_name: str,
    alternate_name: str = "",
    headless: bool = False,
    timeout_sec: int = 60,
    save_html: Path | None = None,
    store_keys: list[str] | None = None,
) -> dict[str, Any]:
    """Search one card in each requested shop and return one result per shop."""
    keys = store_keys or list(STORES)
    results: dict[str, Any] = {"query": card_name, "stores": {}}
    timeout_ms = timeout_sec * 1000
    with Camoufox(headless=headless) as browser:
        page = browser.new_page()
        page.set_default_timeout(timeout_ms)
        for key in keys:
            results["stores"][key] = search_store(page, key, card_name, alternate_name, timeout_ms)
            if save_html and key == keys[-1]:
                save_html.write_text(page.content(), encoding="utf-8")
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="Search a card across DayTradeMagic, UG CardShop, and Vault of Cards.")
    parser.add_argument("card_name", help="Card name to search for")
    parser.add_argument("--alternate-name", default="", help="Optional translated card name to try when the first search has no match")
    parser.add_argument("--stores", nargs="+", choices=STORES, default=list(STORES), help="Stores to search (default: all three)")
    parser.add_argument("--headless", action="store_true", help="Run Camoufox in headless mode")
    parser.add_argument("--timeout", type=int, default=60, help="Timeout in seconds (default: 60)")
    parser.add_argument("--save-html", type=Path, default=None, help="Optional path to save the last results page HTML")
    parser.add_argument("--json", action="store_true", dest="as_json", help="Print JSON results")
    args = parser.parse_args()

    result = search_card(
        card_name=args.card_name,
        alternate_name=args.alternate_name,
        headless=args.headless,
        timeout_sec=args.timeout,
        save_html=args.save_html,
        store_keys=args.stores,
    )
    if args.as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    for key, store_result in result["stores"].items():
        print(f"{store_result['store']}: {store_result['status']} (query: {store_result['query']})")
        for printing in store_result["printings"]:
            print(f"  {printing['edition']}: {printing['price']} × {printing['stock']}")
        if store_result["url"]:
            print(f"  {store_result['url']}")
        if store_result["error"]:
            print(f"  Error: {store_result['error']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
