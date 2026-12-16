"""Deck storage (data/decks.sqlite) and decklist text import/export.

Decks are kept apart from the Scryfall cache so the card DB can be deleted and rebuilt at any time:
entries keep the card name as well as the Scryfall id, and are re-resolved by name if the id is gone.
"""

from __future__ import annotations

import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from _shared import scryfall

DECKS_DB = scryfall.DATA_DIR / "decks.sqlite"
BOARDS = ("commander", "main", "maybe")

SCHEMA = """
CREATE TABLE IF NOT EXISTS decks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    format TEXT NOT NULL DEFAULT 'commander',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS deck_cards (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    deck_id INTEGER NOT NULL REFERENCES decks(id) ON DELETE CASCADE,
    card_id TEXT NOT NULL,
    oracle_id TEXT NOT NULL,
    name TEXT NOT NULL,
    qty INTEGER NOT NULL DEFAULT 1,
    board TEXT NOT NULL DEFAULT 'main',
    category TEXT NOT NULL DEFAULT '',
    added_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_deck_cards_deck ON deck_cards(deck_id);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(path: Path | None = None) -> sqlite3.Connection:
    path = path or DECKS_DB
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(SCHEMA)
    return conn


# ---------------------------------------------------------------- reads


def deck_row(dconn: sqlite3.Connection, deck_id: int) -> sqlite3.Row | None:
    return dconn.execute("SELECT * FROM decks WHERE id=?", (deck_id,)).fetchone()


def load_deck(dconn: sqlite3.Connection, cconn: sqlite3.Connection, deck_id: int, lgs: dict[str, Any]) -> dict[str, Any] | None:
    deck = deck_row(dconn, deck_id)
    if not deck:
        return None
    entries = dconn.execute("SELECT * FROM deck_cards WHERE deck_id=? ORDER BY id", (deck_id,)).fetchall()
    cards = scryfall.cards_by_ids(cconn, [e["card_id"] for e in entries])
    # Card ids missing from the cache (DB rebuilt): re-resolve by name and repair the entries.
    lost = [e for e in entries if e["card_id"] not in cards]
    if lost:
        found = scryfall.resolve_names(cconn, [e["name"] for e in lost], fetch_missing=True)
        for e in lost:
            row = found.get(e["name"])
            if row:
                dconn.execute("UPDATE deck_cards SET card_id=?, oracle_id=? WHERE id=?", (row["id"], row["oracle_id"], e["id"]))
        dconn.commit()
        entries = dconn.execute("SELECT * FROM deck_cards WHERE deck_id=? ORDER BY id", (deck_id,)).fetchall()
        cards = scryfall.cards_by_ids(cconn, [e["card_id"] for e in entries])
    out_entries = []
    for e in entries:
        card = cards.get(e["card_id"])
        if card is not None:
            card = {**card, "lgs": lgs_for(lgs, card["name"])}
        out_entries.append(
            {
                "id": e["id"], "card_id": e["card_id"], "oracle_id": e["oracle_id"], "name": e["name"],
                "qty": e["qty"], "board": e["board"], "category": e["category"], "card": card,
            }
        )
    return {**dict(deck), "entries": out_entries}


def lgs_for(lgs: dict[str, Any], name: str) -> dict[str, Any] | None:
    key = scryfall.name_key(name)
    return lgs.get(key) or lgs.get(scryfall.name_key(name.split(" // ", 1)[0]))


def list_decks(dconn: sqlite3.Connection, cconn: sqlite3.Connection) -> list[dict[str, Any]]:
    decks = dconn.execute("SELECT * FROM decks ORDER BY updated_at DESC").fetchall()
    entries = dconn.execute("SELECT deck_id, card_id, qty, board FROM deck_cards").fetchall()
    cards = scryfall.cards_by_ids(cconn, [e["card_id"] for e in entries])
    by_deck: dict[int, list[sqlite3.Row]] = {}
    for e in entries:
        by_deck.setdefault(e["deck_id"], []).append(e)
    out = []
    for d in decks:
        rows = by_deck.get(d["id"], [])
        commanders = [cards[e["card_id"]] for e in rows if e["board"] == "commander" and e["card_id"] in cards]
        main = [e for e in rows if e["board"] in ("commander", "main")]
        identity_src = commanders or [cards[e["card_id"]] for e in main if e["card_id"] in cards]
        identity = scryfall._sort_colors(c for card in identity_src for c in card["color_identity"])
        price = sum((cards[e["card_id"]]["prices"]["usd"] or 0) * e["qty"] for e in main if e["card_id"] in cards)
        cover = commanders[0]["id"] if commanders else (main[0]["card_id"] if main else None)
        out.append(
            {
                **dict(d),
                "card_count": sum(e["qty"] for e in main),
                "commanders": [{"id": c["id"], "name": c["name"]} for c in commanders],
                "color_identity": identity,
                "cover_id": cover,
                "price_usd": round(price, 2),
            }
        )
    return out


# ---------------------------------------------------------------- writes


def touch(dconn: sqlite3.Connection, deck_id: int) -> None:
    dconn.execute("UPDATE decks SET updated_at=? WHERE id=?", (now(), deck_id))


def create_deck(dconn: sqlite3.Connection, name: str, description: str = "") -> int:
    ts = now()
    cur = dconn.execute(
        "INSERT INTO decks(name, description, format, created_at, updated_at) VALUES (?, ?, 'commander', ?, ?)",
        (name.strip() or "Untitled deck", description, ts, ts),
    )
    dconn.commit()
    return int(cur.lastrowid)


def add_card(
    dconn: sqlite3.Connection, deck_id: int, row: sqlite3.Row, qty: int = 1, board: str = "main", category: str = ""
) -> int:
    """Add a card; merges with an existing entry of the same card on the same board."""
    board = board if board in BOARDS else "main"
    existing = dconn.execute(
        "SELECT id, qty FROM deck_cards WHERE deck_id=? AND oracle_id=? AND board=?", (deck_id, row["oracle_id"], board)
    ).fetchone()
    if existing:
        dconn.execute("UPDATE deck_cards SET qty=? WHERE id=?", (existing["qty"] + qty, existing["id"]))
        entry_id = existing["id"]
    else:
        cur = dconn.execute(
            "INSERT INTO deck_cards(deck_id, card_id, oracle_id, name, qty, board, category, added_at) VALUES (?,?,?,?,?,?,?,?)",
            (deck_id, row["id"], row["oracle_id"], row["name"], qty, board, category, now()),
        )
        entry_id = int(cur.lastrowid)
    touch(dconn, deck_id)
    dconn.commit()
    return entry_id


# ---------------------------------------------------------------- text import / export

# 1x Sol Ring (c21) 263 *F* [Ramp,Artifact{top}] ^Have,#37d67a^
LINE_RE = re.compile(
    r"""^\s*
    (?:(?P<qty>\d+)\s*[xX]?\s+)?                 # quantity
    (?P<name>.+?)                                 # card name
    (?:\s+\((?P<set>[A-Za-z0-9]{2,6})\)           # (set)
       (?:\s+(?P<num>[^\s\[\]*^]+))?)?            # collector number
    (?:\s+\*[A-Za-z-]+\*)*                        # *F* foil / *CMDR* markers
    (?:\s*\[(?P<cats>[^\]]*)\])?                  # [Category, ...]
    (?:\s*\^[^^]*\^)?                             # ^tags^
    \s*$""",
    re.X,
)
HEADER_RE = re.compile(r"^\s*(?://+|#+)\s*(.+?)\s*(?:\(\d+\))?\s*:?\s*$|^\s*([A-Za-z][\w &'/-]*?)\s*(?:\(\d+\))?\s*:\s*$")
TYPE_NAMES = {"creature", "creatures", "instant", "instants", "sorcery", "sorceries", "artifact", "artifacts",
              "enchantment", "enchantments", "planeswalker", "planeswalkers", "land", "lands", "battle", "battles"}
# Section lines that Moxfield / Arena / MTGO exports write without "//" or ":".
BARE_HEADERS = {"commander", "commanders", "deck", "main", "mainboard", "main deck", "library", "sideboard", "side",
                "maybeboard", "maybe", "considering", "companion"} | TYPE_NAMES


def board_for_header(header: str) -> tuple[str, str]:
    """(board, category) implied by a section header."""
    h = header.strip().lower()
    if h.startswith("commander"):
        return "commander", ""
    if h.startswith(("maybe", "considering", "sideboard", "side", "companion")):
        return "maybe", ""
    if h in ("deck", "main", "mainboard", "main deck", "library") or h in TYPE_NAMES:
        return "main", ""
    return "main", header.strip()


def parse_decklist(text: str) -> list[dict[str, Any]]:
    """Parse MTGO/Arena/Archidekt/Moxfield-style lists into {qty, name, set, number, board, category}."""
    items: list[dict[str, Any]] = []
    board, category = "main", ""
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        bare = re.sub(r"\s*(?:\(\d+\))?\s*:?$", "", line).strip().lower()
        if bare in BARE_HEADERS:
            board, category = board_for_header(bare)
            continue
        header = HEADER_RE.match(line)
        if header and not re.match(r"^\s*\d", line):
            board, category = board_for_header(header.group(1) or header.group(2))
            continue
        if line.lower().startswith(("sideboard", "maybeboard")):
            board, category = "maybe", ""
            continue
        m = LINE_RE.match(line)
        if not m:
            continue
        item_board, item_cat = board, category
        cats_raw = m.group("cats") or ""
        if cats_raw:
            first = re.sub(r"\{[^}]*\}", "", cats_raw.split(",")[0]).strip()
            if "nodeck" in cats_raw.lower():
                item_board = "maybe"
            if first.lower().startswith("commander"):
                item_board, item_cat = "commander", ""
            elif first.lower().startswith("maybe"):
                item_board, item_cat = "maybe", ""
            elif first and first.lower() not in TYPE_NAMES:
                item_cat = first
            elif first:
                item_cat = ""
        if "*CMDR*" in line.upper():
            item_board = "commander"
        items.append(
            {
                "qty": int(m.group("qty") or 1),
                "name": m.group("name").strip(),
                "set": (m.group("set") or "").lower(),
                "number": m.group("num") or "",
                "board": item_board,
                "category": item_cat,
            }
        )
    return items


def import_items(dconn: sqlite3.Connection, cconn: sqlite3.Connection, deck_id: int, items: list[dict[str, Any]]) -> list[str]:
    """Resolve and add parsed items. Returns the names that could not be found."""
    prints = scryfall.resolve_prints(cconn, [(i["set"], i["number"]) for i in items if i["set"] and i["number"]])
    names = scryfall.resolve_names(cconn, [i["name"] for i in items if (i["set"], i["number"]) not in prints])
    missing = []
    for item in items:
        row = prints.get((item["set"], item["number"])) if item["set"] and item["number"] else None
        if row is not None and scryfall.name_key(row["name"].split(" // ")[0]) != scryfall.name_key(item["name"].split(" // ")[0]):
            row = None  # set/number pointed at a different card; trust the name
        row = row or names.get(item["name"]) or scryfall.resolve_names(cconn, [item["name"]]).get(item["name"])
        if row is None:
            missing.append(item["name"])
            continue
        add_card(dconn, deck_id, row, item["qty"], item["board"], item["category"])
    return missing


def export_text(deck: dict[str, Any], with_categories: bool = True) -> str:
    groups: dict[str, list[dict[str, Any]]] = {}
    for e in deck["entries"]:
        if e["board"] == "commander":
            key = "Commander"
        elif e["board"] == "maybe":
            key = "Maybeboard"
        else:
            key = e["category"] if with_categories and e["category"] else "Deck"
        groups.setdefault(key, []).append(e)
    order = ["Commander"] + sorted(k for k in groups if k not in ("Commander", "Deck", "Maybeboard")) + ["Deck", "Maybeboard"]
    lines = []
    for key in order:
        if key not in groups:
            continue
        lines.append(f"// {key}")
        for e in sorted(groups[key], key=lambda x: x["name"]):
            card = e["card"] or {}
            suffix = f" ({card['set'].upper()}) {card['collector_number']}" if card.get("set") else ""
            lines.append(f"{e['qty']} {e['name']}{suffix}")
        lines.append("")
    return "\n".join(lines).strip() + "\n"
