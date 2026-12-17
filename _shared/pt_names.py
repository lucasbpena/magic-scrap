"""Portuguese (pt-BR) card names, used as the fallback query on every shop.

`lookup()` reads the hand-kept table `card_names_pt.json` first, then asks Scryfall for a Portuguese
printing. Cards never printed in Portuguese are simply absent from the result.
"""

import json
import sys
from collections.abc import Iterable
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote

try:
    from _shared import scryfall
except ImportError:  # imported by a script run as: uv run _shared/<script>.py
    import scryfall  # type: ignore[no-redef]

TABLE_PATH = Path(__file__).with_name("card_names_pt.json")


def load_table() -> dict[str, dict[str, str]]:
    """`scryfall.name_key(English name)` -> {portuguese, source} from `card_names_pt.json`."""
    if not TABLE_PATH.exists():
        return {}
    return {
        scryfall.name_key(row["english"]): {"portuguese": row.get("portuguese") or "", "source": row.get("source") or ""}
        for row in json.loads(TABLE_PATH.read_text(encoding="utf-8"))
        if row.get("english")
    }


def fetch_by_oracle_id(oracle_ids: list[str], timeout_sec: int = 20) -> dict[str, str]:
    """Oracle id -> Portuguese printed name, from Scryfall's search API."""
    found: dict[str, str] = {}
    for i in range(0, len(oracle_ids), 15):
        query = "lang:pt (" + " or ".join(f"oracleid:{oid}" for oid in oracle_ids[i : i + 15]) + ")"
        try:
            data = scryfall._api(f"{scryfall.SEARCH_URL}?q={quote(query)}", timeout=timeout_sec)
        except HTTPError as exc:
            if exc.code == 404:  # none of these cards has a Portuguese printing
                continue
            raise
        for card in data.get("data", []):
            faces = card.get("card_faces") or [{}]
            name = card.get("printed_name") or faces[0].get("printed_name") or ""
            if name and card.get("oracle_id"):
                found.setdefault(card["oracle_id"], name)
    return found


def lookup(names: Iterable[str]) -> dict[str, str]:
    """English name -> Portuguese name, for the names that have one.

    A Scryfall failure is reported and leaves those names out, so a scrape can still run in English;
    the next run picks the Portuguese names up and retries the cards that were not found.
    """
    names = list(dict.fromkeys(names))
    table = load_table()
    found = {n: pt for n in names if (pt := table.get(scryfall.name_key(n), {}).get("portuguese"))}
    missing = [n for n in names if n not in found]
    if not missing:
        return found
    conn = scryfall.connect()
    try:
        rows = scryfall.resolve_names(conn, missing, fuzzy=False)
        by_oracle = fetch_by_oracle_id(list(dict.fromkeys(r["oracle_id"] for r in rows.values() if r["oracle_id"])))
        found.update({n: by_oracle[r["oracle_id"]] for n, r in rows.items() if r["oracle_id"] in by_oracle})
    except OSError as exc:
        print(f"Portuguese name lookup failed ({exc}); {len(missing)} cards have no fallback name", file=sys.stderr)
    finally:
        conn.close()
    return found
