"""Fetch recommended cards or precon decklists from EDHREC and enrich with Scryfall/PT-BR."""

import argparse
import csv
import io
import json
import re
import sys
import time
import unicodedata
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlparse
from urllib.request import Request, urlopen

EDHREC_BASE = "https://edhrec.com"
EDHREC_JSON_BASE = "https://json.edhrec.com/pages"
SCRYFALL_COLLECTION_URL = "https://api.scryfall.com/cards/collection"
SCRYFALL_SEARCH_URL = "https://api.scryfall.com/cards/search"
PT_NAMES_PATH = Path(__file__).with_name("card_names_pt.json")
USER_AGENT = "magic-scrap/1.0 (https://github.com/local/magic-scrap)"

CSV_FIELDS = (
    "name",
    "name_pt",
    "count",
    "slug",
    "url",
    "scryfall_url",
    "num_decks",
    "potential_decks",
    "inclusion",
    "synergy",
    "lift",
    "sections",
)


class _PreconParser(HTMLParser):
    """Parse the decklist catalog from an EDHREC precon HTML page."""

    def __init__(self) -> None:
        super().__init__()
        self.title = ""
        self._in_title = False
        self._in_group_title = False
        self._in_group_label = False
        self._in_card_link = False
        self._in_count = False
        self._in_card_name = False
        self._current_group = ""
        self._current_href = ""
        self._current_count = ""
        self._current_name = ""
        self.entries: list[dict[str, Any]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        d = dict(attrs)
        cls = d.get("class") or ""
        if tag == "h1" and "UwzunG_heading" in cls:
            self._in_title = True
        elif tag == "h3" and "_dGxrq_groupTitle" in cls:
            self._in_group_title = True
        elif self._in_group_title and tag == "span" and "NkPB9q_label" in cls:
            self._in_group_label = True
            self._current_group = ""
        elif tag == "a" and "_dGxrq_card" in cls:
            self._in_card_link = True
            self._current_href = d.get("href") or ""
            self._current_count = ""
            self._current_name = ""
        elif self._in_card_link and tag == "strong" and "_dGxrq_count" in cls:
            self._in_count = True
        elif self._in_card_link and tag == "span" and not self._in_count:
            self._in_card_name = True

    def handle_endtag(self, tag: str) -> None:
        if self._in_title and tag == "h1":
            self._in_title = False
        elif self._in_group_label and tag == "span":
            self._in_group_label = False
        elif self._in_group_title and tag == "h3":
            self._in_group_title = False
        elif self._in_count and tag == "strong":
            self._in_count = False
        elif self._in_card_name and tag == "span":
            self._in_card_name = False
        elif self._in_card_link and tag == "a":
            self._in_card_link = False
            self.entries.append(
                {
                    "group": self._current_group.strip() or "Other",
                    "count": int(self._current_count.strip() or "1"),
                    "name": self._current_name.strip(),
                    "href": self._current_href,
                }
            )

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title += data
        elif self._in_group_label:
            self._current_group += data
        elif self._in_count:
            self._current_count += data
        elif self._in_card_name:
            self._current_name += data


def slugify_card_name(name: str) -> str:
    """Convert a card or precon name to an EDHREC URL slug."""
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    ascii_name = ascii_name.replace("'", "").replace("\u2019", "")
    return re.sub(r"[^a-z0-9]+", "-", ascii_name.lower()).strip("-")


def resolve_candidate_paths(target: str, page_type: str = "auto") -> list[str]:
    """Resolve a card/precon name, path, or EDHREC URL into candidate page paths."""
    raw = target.strip()
    if raw.startswith(("http://", "https://")):
        path = urlparse(raw).path.strip("/")
        if path == "top":
            return ["top/year", "top/month", "top/week"]
        return [path] if path else []

    cleaned = raw.strip("/")
    if page_type == "auto" and cleaned.lower() in {"top", "top-cards", "top cards"}:
        return ["top/year", "top/month", "top/week"]
    if "/" in cleaned:
        return [cleaned]

    slug = slugify_card_name(cleaned)
    if not slug:
        return []
    if page_type == "precon":
        return [f"precons/{slug}"]
    if page_type == "commander":
        return [f"commanders/{slug}"]
    if page_type == "card":
        return [f"cards/{slug}"]
    return [f"commanders/{slug}", f"cards/{slug}"]


def fetch_edhrec_page(page_path: str, timeout_sec: int = 20) -> dict[str, Any]:
    """Fetch the raw JSON payload for an EDHREC page path."""
    url = f"{EDHREC_JSON_BASE}/{page_path}.json"
    req = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urlopen(req, timeout=timeout_sec) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_precon_page(page_path: str, timeout_sec: int = 20, sections_filter: list[str] | None = None) -> dict[str, Any]:
    """Fetch and parse an EDHREC precon decklist from its HTML page."""
    url = f"{EDHREC_BASE}/{page_path}"
    req = Request(url, headers={"User-Agent": USER_AGENT})
    with urlopen(req, timeout=timeout_sec) as resp:
        html = resp.read().decode("utf-8", errors="replace")

    parser = _PreconParser()
    parser.feed(html)
    if not parser.entries:
        raise RuntimeError(f"No precon decklist entries found at {url}")

    wanted = {s.strip().lower() for s in sections_filter} if sections_filter else None
    sections: dict[str, list[dict[str, Any]]] = {}
    by_slug: dict[str, dict[str, Any]] = {}

    for entry in parser.entries:
        group = entry["group"]
        if wanted is not None and group.lower() not in wanted:
            continue
        href = entry["href"]
        slug = href.rstrip("/").split("/")[-1] if href else slugify_card_name(entry["name"])
        card = {
            "name": entry["name"],
            "name_pt": "",
            "count": entry["count"],
            "slug": slug,
            "url": f"{EDHREC_BASE}{href}" if href.startswith("/") else href,
            "scryfall_url": "",
            "num_decks": None,
            "potential_decks": None,
            "inclusion": None,
            "synergy": None,
            "lift": None,
        }
        sections.setdefault(group, []).append(card)
        if slug not in by_slug:
            by_slug[slug] = {**card, "sections": [group]}
        elif group not in by_slug[slug]["sections"]:
            by_slug[slug]["sections"].append(group)

    return {
        "query": parser.title.strip() or page_path,
        "page_path": page_path,
        "url": url,
        "total_unique_cards": len(by_slug),
        "sections": sections,
        "cards": list(by_slug.values()),
    }


def _format_cardview(view: dict[str, Any]) -> dict[str, Any]:
    num_decks = view.get("num_decks")
    potential = view.get("potential_decks")
    inclusion = (
        round(num_decks / potential, 4)
        if isinstance(num_decks, (int, float)) and isinstance(potential, (int, float)) and potential > 0
        else None
    )
    rel_url = view.get("url", "")
    return {
        "name": view.get("name", ""),
        "name_pt": "",
        "count": 1,
        "slug": view.get("slug") or view.get("sanitized", ""),
        "url": f"{EDHREC_BASE}{rel_url}" if rel_url.startswith("/") else rel_url,
        "scryfall_url": "",
        "num_decks": num_decks,
        "potential_decks": potential,
        "inclusion": inclusion,
        "synergy": view.get("synergy"),
        "lift": view.get("lift"),
    }


def extract_cards(data: dict[str, Any], page_path: str, sections_filter: list[str] | None = None) -> dict[str, Any]:
    """Extract per-section and deduplicated card lists from an EDHREC page payload."""
    json_dict = data.get("container", {}).get("json_dict", {})
    cardlists = json_dict.get("cardlists", [])
    wanted = {s.strip().lower() for s in sections_filter} if sections_filter else None

    sections: dict[str, list[dict[str, Any]]] = {}
    by_slug: dict[str, dict[str, Any]] = {}

    for cardlist in cardlists:
        header = cardlist.get("header") or cardlist.get("tag") or "Other"
        if wanted is not None and header.lower() not in wanted:
            continue
        items: list[dict[str, Any]] = []
        for view in cardlist.get("cardviews", []):
            card = _format_cardview(view)
            items.append(card)
            key = card["slug"] or card["name"]
            if key not in by_slug:
                by_slug[key] = {**card, "sections": [header]}
            elif header not in by_slug[key]["sections"]:
                by_slug[key]["sections"].append(header)
        sections[header] = items

    return {
        "query": data.get("header") or page_path,
        "page_path": page_path,
        "url": f"{EDHREC_BASE}/{page_path}",
        "total_unique_cards": len(by_slug),
        "sections": sections,
        "cards": list(by_slug.values()),
    }


def _load_local_pt_lookup() -> dict[str, dict[str, str]]:
    if not PT_NAMES_PATH.exists():
        return {}
    rows = json.loads(PT_NAMES_PATH.read_text(encoding="utf-8"))
    lookup: dict[str, dict[str, str]] = {}
    for row in rows:
        en = (row.get("english") or "").strip().lower()
        if en:
            lookup[en] = {
                "portuguese": row.get("portuguese", ""),
                "source": row.get("source", ""),
            }
    return lookup


def _scryfall_collection(names: list[str], timeout_sec: int) -> dict[str, dict[str, str]]:
    found: dict[str, dict[str, str]] = {}
    headers = {"Content-Type": "application/json", "Accept": "application/json", "User-Agent": USER_AGENT}
    for i in range(0, len(names), 75):
        chunk = names[i : i + 75]
        payload = json.dumps({"identifiers": [{"name": n} for n in chunk]}).encode("utf-8")
        req = Request(SCRYFALL_COLLECTION_URL, data=payload, headers=headers)
        with urlopen(req, timeout=timeout_sec) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        for card in data.get("data", []):
            uri = (card.get("scryfall_uri") or "").split("?")[0]
            info = {"scryfall_url": uri, "oracle_id": card.get("oracle_id", "")}
            found[card["name"].lower()] = info
            if " // " in card["name"]:
                found[card["name"].split(" // ", 1)[0].lower()] = info
        if i + 75 < len(names):
            time.sleep(0.1)
    return found


def _scryfall_pt_names(oracle_ids: list[str], timeout_sec: int) -> dict[str, str]:
    pt_by_oracle: dict[str, str] = {}
    headers = {"Accept": "application/json", "User-Agent": USER_AGENT}
    for i in range(0, len(oracle_ids), 15):
        chunk = oracle_ids[i : i + 15]
        query = "lang:pt (" + " or ".join(f"oracleid:{oid}" for oid in chunk) + ")"
        url = f"{SCRYFALL_SEARCH_URL}?q={quote(query)}"
        req = Request(url, headers=headers)
        try:
            with urlopen(req, timeout=timeout_sec) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            for card in data.get("data", []):
                oid = card.get("oracle_id", "")
                pt_name = card.get("printed_name") or ""
                if not pt_name and card.get("card_faces"):
                    pt_name = card["card_faces"][0].get("printed_name") or ""
                if oid and pt_name and oid not in pt_by_oracle:
                    pt_by_oracle[oid] = pt_name
        except HTTPError as exc:
            if exc.code != 404:
                raise
        if i + 15 < len(oracle_ids):
            time.sleep(0.1)
    return pt_by_oracle


def enrich_cards_with_scryfall(cards: list[dict[str, Any]], timeout_sec: int = 20) -> None:
    """Populate `scryfall_url` and `name_pt` on cards using local cache + Scryfall API."""
    local = _load_local_pt_lookup()
    missing_names: list[str] = []

    for card in cards:
        hit = local.get(card["name"].strip().lower())
        if hit:
            card["scryfall_url"] = card["scryfall_url"] or hit["source"]
            card["name_pt"] = card["name_pt"] or hit["portuguese"]
        if not card["scryfall_url"] or not card["name_pt"]:
            missing_names.append(card["name"])

    if not missing_names:
        return

    unique_missing = list(dict.fromkeys(missing_names))
    scry = _scryfall_collection(unique_missing, timeout_sec=timeout_sec)
    oracle_ids: list[str] = []
    for card in cards:
        info = scry.get(card["name"].strip().lower())
        if info:
            card["scryfall_url"] = card["scryfall_url"] or info["scryfall_url"]
            if not card["name_pt"] and info["oracle_id"]:
                oracle_ids.append(info["oracle_id"])

    if oracle_ids:
        pt_by_oid = _scryfall_pt_names(list(dict.fromkeys(oracle_ids)), timeout_sec=timeout_sec)
        for card in cards:
            if not card["name_pt"]:
                info = scry.get(card["name"].strip().lower())
                if info and info["oracle_id"] in pt_by_oid:
                    card["name_pt"] = pt_by_oid[info["oracle_id"]]


def get_cards_for_card(
    target: str,
    page_type: str = "auto",
    timeout_sec: int = 20,
    sections_filter: list[str] | None = None,
    enrich: bool = False,
) -> dict[str, Any]:
    """Fetch and extract cards for a card, commander, top page, or precon."""
    candidates = resolve_candidate_paths(target, page_type=page_type)
    if not candidates:
        raise ValueError(f"Could not resolve an EDHREC path from {target!r}")

    last_error: Exception | None = None
    result: dict[str, Any] | None = None
    for path in candidates:
        try:
            if path.startswith("precons/"):
                result = fetch_precon_page(path, timeout_sec=timeout_sec, sections_filter=sections_filter)
            else:
                data = fetch_edhrec_page(path, timeout_sec=timeout_sec)
                result = extract_cards(data, path, sections_filter=sections_filter)
            break
        except HTTPError as exc:
            last_error = exc
            if exc.code in {403, 404}:
                continue
            raise
        except URLError:
            raise

    if result is None:
        raise RuntimeError(f"EDHREC page not found for {target!r} (tried: {', '.join(candidates)}): {last_error}")

    if enrich:
        enrich_cards_with_scryfall(result["cards"], timeout_sec=timeout_sec)
    return result


def format_csv(cards: list[dict[str, Any]]) -> str:
    """Serialize deduplicated EDHREC cards to CSV text."""
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=CSV_FIELDS)
    writer.writeheader()
    for card in cards:
        row = {**card, "sections": "; ".join(card.get("sections", []))}
        writer.writerow({field: row.get(field, "") for field in CSV_FIELDS})
    return buf.getvalue()


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch recommended cards or precon decklists from EDHREC.")
    parser.add_argument("card", nargs="?", default=None, help="Card/precon name, EDHREC path (e.g. precons/cavalry-charge), or full EDHREC URL")
    parser.add_argument("--precon", default=None, help="EDHREC precon URL (e.g. https://edhrec.com/precons/cavalry-charge), path, or name")
    parser.add_argument("--type", choices=("auto", "commander", "card", "precon"), default="auto", dest="page_type", help="EDHREC page type (default: auto)")
    parser.add_argument("--section", action="append", default=None, help="Filter to specific section header(s), e.g. --section 'Top Cards'")
    parser.add_argument("--enrich", action="store_true", help="Populate Scryfall links and Portuguese names (always enabled for CSV)")
    parser.add_argument("--timeout", type=int, default=20, help="HTTP timeout in seconds (default: 20)")
    parser.add_argument("--out", type=Path, default=None, help="Optional path to write JSON or CSV output (detected by .csv extension)")
    parser.add_argument("--json", action="store_true", dest="as_json", help="Print full JSON output")
    parser.add_argument("--csv", action="store_true", dest="as_csv", help="Print CSV output")
    args = parser.parse_args()

    target = args.precon or args.card
    if not target:
        parser.error("provide a card/URL argument or --precon <url>")
    page_type = "precon" if args.precon else args.page_type

    wants_csv = args.as_csv or (args.out is not None and args.out.suffix.lower() == ".csv")
    try:
        result = get_cards_for_card(
            target,
            page_type=page_type,
            timeout_sec=args.timeout,
            sections_filter=args.section,
            enrich=args.enrich or wants_csv,
        )
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        if wants_csv:
            args.out.write_text(format_csv(result["cards"]), encoding="utf-8")
        else:
            args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    if args.as_csv:
        print(format_csv(result["cards"]), end="")
        return 0

    if args.as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    print(f"{result['query']} ({result['url']}) — {result['total_unique_cards']} unique cards")
    for section, items in result["sections"].items():
        print(f"  {section}: {len(items)} cards")
    return 0


if __name__ == "__main__":
    sys.exit(main())
