"""Search cards on the LGS shops: one thread and one browser per shop, each with its own rate limit.

Every shop is searched in English first, then in Portuguese when the English name finds nothing.
"""

import argparse
import json
import re
import sys
import threading
import time
import unicodedata
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urljoin

from camoufox.sync_api import Camoufox

try:
    from _shared import pt_names
except ImportError:  # run as a script: uv run _shared/scraper.py
    import pt_names  # type: ignore[no-redef]


# `delay`: seconds each shop is left alone between two searches (its own rate limit).
STORES: dict[str, dict[str, Any]] = {
    "daytrade": {
        "label": "DayTradeMagic",
        "delay": 6.0,
        "home": "https://www.daytrademagic.com.br/?view=ecom/home",
    },
    "ugcardshop": {
        "label": "UG CardShop",
        "delay": 2.0,
        "home": "https://www.ugcardshop.com.br/?view=ecom/home",
        "search": "https://www.ugcardshop.com.br/?view=ecom/itens&id=312903&searchExactMatch=&busca={query}&x=0&y=0",
    },
    "vault": {
        "label": "Vault of Cards",
        "delay": 2.0,
        "home": "https://www.vaultofcards.com.br/?view=ecom/home",
        "search": "https://www.vaultofcards.com.br/?view=ecom/itens&id=45050&searchExactMatch=&busca={query}&btnEnviar=1",
    },
}


RETRY_STATUSES = {"error", "blocked"}
TIMEOUT_MS = 60000


def front_face(name: str) -> str:
    """Shops list double-faced/split cards by their front face."""
    return name.split(" // ", 1)[0].strip()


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


def _search_on_page(page: Any, store: dict[str, Any], card_name: str, timeout_ms: int) -> None:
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


def _blocked_title(page: Any) -> str:
    """Title of a Cloudflare/denied page, or "" when the shop's page loaded."""
    title = page.title()
    # Cloudflare's browser check can finish shortly after the first document load;
    # avoid mistaking its interstitial for no results.
    for _ in range(15):
        if "just a moment" not in title.lower():
            break
        page.wait_for_timeout(1000)
        title = page.title()
    return title if re.search(r"just a moment|access denied", title, re.I) else ""


class RateLimit:
    """Keeps `delay` seconds between the end of one search and the start of the next."""

    def __init__(self, delay: float, stop: threading.Event | None = None) -> None:
        self.delay = delay
        self.stop = stop or threading.Event()
        self._ready_at = 0.0

    def wait(self) -> None:
        self.stop.wait(max(0.0, self._ready_at - time.monotonic()))

    def done(self) -> None:
        self._ready_at = time.monotonic() + self.delay


def search_queries(card_name: str, alternate_name: str = "") -> list[str]:
    """Queries for one card, in order: English, then Portuguese."""
    return list(dict.fromkeys(q for q in (card_name, alternate_name) if q))


def needs_search(result: dict[str, Any] | None, card_name: str, alternate_name: str = "") -> bool:
    """True when a saved result is missing, failed, or was not found before every query was tried."""
    if not result or result.get("status") in RETRY_STATUSES:
        return True
    return result.get("status") == "not_found" and result.get("query") != search_queries(card_name, alternate_name)[-1]


def search_store(
    page: Any,
    store_key: str,
    card_name: str,
    alternate_name: str = "",
    timeout_ms: int = TIMEOUT_MS,
    limit: RateLimit | None = None,
) -> dict[str, Any]:
    """Search one card on one shop; `alternate_name` (Portuguese) is tried when `card_name` finds nothing."""
    store = STORES[store_key]
    limit = limit or RateLimit(store["delay"])
    result: dict[str, Any] = {
        "store": store["label"],
        "status": "not_found",
        "query": card_name,
        "url": "",
        "printings": [],
        "error": "",
    }
    queries = search_queries(card_name, alternate_name)
    wanted = {normalize_name(q) for q in queries}

    def read_printings() -> bool:
        result["url"] = page.url
        printings = extract_printings(page)
        if printings:
            in_stock = any(p["stock"] for p in printings)
            result.update(printings=printings, status="in_stock" if in_stock else "out_of_stock", error="")
        return bool(printings)

    for query in queries:
        limit.wait()
        try:
            _search_on_page(page, store, query, timeout_ms)
            result["query"] = query
            result["url"] = page.url
            if blocked := _blocked_title(page):
                result.update(status="blocked", error=blocked)
                continue
            # DayTradeMagic often redirects an exact match directly to its card page.
            if read_printings():
                return result
            # Ignore similar-name hits; they can be different cards or products. Stock and price on
            # the results page may be digit sprites, so the card page is the reliable source.
            for candidate in extract_search_cards(page):
                if normalize_name(candidate["name"]) not in wanted:
                    continue
                page.goto(candidate["url"], wait_until="domcontentloaded", timeout=timeout_ms)
                if blocked := _blocked_title(page):
                    result.update(status="blocked", error=blocked)
                    break
                if read_printings():
                    return result
        except Exception as exc:
            result.update(status="error", error=str(exc)[:240])
        finally:
            limit.done()

    return result


_launch_lock = threading.Lock()


def scrape_stores(
    jobs: dict[str, list[dict[str, Any]]],
    on_result: Callable[[str, dict[str, Any], dict[str, Any]], None],
    headless: bool = True,
    timeout_ms: int = TIMEOUT_MS,
    delay: float | None = None,
    save_html: Path | None = None,
) -> dict[str, str]:
    """Search every shop at once: one thread, one browser and one rate limit per shop.

    `jobs` maps a store key to its cards, each a dict with `name` and optionally `name_pt`.
    `on_result(store_key, card, result)` runs after every card, never from two threads at a time, so
    it can write shared files. `delay` overrides every shop's own rate limit.
    Returns store key -> error for the shops whose thread died; the other shops still finish.
    """
    stop = threading.Event()
    result_lock = threading.Lock()

    def run(key: str, cards: list[dict[str, Any]]) -> None:
        limit = RateLimit(STORES[key]["delay"] if delay is None else delay, stop)
        label = STORES[key]["label"]
        # Playwright's sync API is bound to its thread, so each thread opens its own browser.
        browser_context = Camoufox(headless=headless)
        with _launch_lock:
            browser = browser_context.__enter__()
        try:
            page = browser.new_page()
            page.set_default_timeout(timeout_ms)
            for index, card in enumerate(cards, start=1):
                if stop.is_set():
                    return
                result = search_store(page, key, card["name"], card.get("name_pt") or "", timeout_ms, limit)
                if stop.is_set() and result["status"] in RETRY_STATUSES:
                    return
                with result_lock:
                    on_result(key, card, result)
                    print(f"[{label}] {index}/{len(cards)} {card['name']}: {result['status']}", file=sys.stderr, flush=True)
            if save_html:
                save_html.with_stem(f"{save_html.stem}.{key}").write_text(page.content(), encoding="utf-8")
        finally:
            browser_context.__exit__(None, None, None)

    jobs = {key: cards for key, cards in jobs.items() if cards}
    if not jobs:
        return {}
    failed: dict[str, str] = {}
    with ThreadPoolExecutor(len(jobs), thread_name_prefix="store") as pool:
        futures = {key: pool.submit(run, key, cards) for key, cards in jobs.items()}
        try:
            for key, future in futures.items():
                if exc := future.exception():
                    failed[key] = f"{type(exc).__name__}: {exc}"
                    print(f"[{STORES[key]['label']}] stopped: {failed[key]}", file=sys.stderr, flush=True)
        except KeyboardInterrupt:
            stop.set()  # let each thread close its browser; finished cards are already saved
            raise
    return failed


def search_card(
    card_name: str,
    alternate_name: str = "",
    headless: bool = False,
    timeout_sec: int = 60,
    save_html: Path | None = None,
    store_keys: list[str] | None = None,
) -> dict[str, Any]:
    """Search one card in each requested shop, in parallel, and return one result per shop.

    Without `alternate_name`, the Portuguese name is looked up.
    """
    keys = store_keys or list(STORES)
    alternate_name = alternate_name or pt_names.lookup([card_name]).get(card_name, "")
    card = {"name": front_face(card_name), "name_pt": front_face(alternate_name)}
    found: dict[str, Any] = {}
    failed = scrape_stores(
        {key: [card] for key in keys},
        lambda key, _card, result: found.update({key: result}),
        headless=headless,
        timeout_ms=timeout_sec * 1000,
        save_html=save_html,
    )
    for key, error in failed.items():
        found.setdefault(
            key,
            {"store": STORES[key]["label"], "status": "error", "query": card_name, "url": "", "printings": [], "error": error},
        )
    return {"query": card_name, "stores": {key: found[key] for key in keys}}


def main() -> int:
    parser = argparse.ArgumentParser(description="Search a card across DayTradeMagic, UG CardShop, and Vault of Cards.")
    parser.add_argument("card_name", help="Card name to search for")
    parser.add_argument("--alternate-name", default="", help="Portuguese name to try when the first search has no match (default: looked up)")
    parser.add_argument("--stores", nargs="+", choices=STORES, default=list(STORES), help="Stores to search (default: all three)")
    parser.add_argument("--headless", action="store_true", help="Run Camoufox in headless mode")
    parser.add_argument("--timeout", type=int, default=60, help="Timeout in seconds (default: 60)")
    parser.add_argument("--save-html", type=Path, default=None, help="Save each shop's last page as <stem>.<store><suffix>")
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
