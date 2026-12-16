"""Local Scryfall card database: bulk sync, cached API lookups, images, mana symbols, role tags.

Everything is stored under `data/` at the workspace root (gitignored, safe to delete and rebuild):
    data/scryfall.sqlite   cards (oracle text, mana cost in Scryfall {W}{U} notation, faces, prices,
                           legality, game changers), mana symbols, deck-role tags, sync metadata
    data/images/<size>/    card images, downloaded from Scryfall's CDN on first use
    data/symbols/          mana/tap symbol SVGs
    data/bulk/             the last downloaded bulk files

Run from the workspace root:
    uv run _shared/scryfall.py sync                  # Oracle Cards bulk + symbols + role tags (~45 MB download)
    uv run _shared/scryfall.py status
    uv run _shared/scryfall.py card "Sol Ring"       # print one card (fetched from the API if not cached)
    uv run _shared/scryfall.py csv edh-sidar.csv --images   # cache every card of a CSV (+ prefetch images)

Scryfall asks for a User-Agent, an Accept header and <= 10 API requests per second; `_api()` enforces
that. Image and bulk downloads come from the CDN (`*.scryfall.io`), which is not rate limited.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import json
import os
import re
import sqlite3
import sys
import threading
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = Path(os.environ.get("MAGIC_SCRAP_DATA", ROOT / "data"))
DB_PATH = DATA_DIR / "scryfall.sqlite"
IMAGE_DIR = DATA_DIR / "images"
SYMBOL_DIR = DATA_DIR / "symbols"
BULK_DIR = DATA_DIR / "bulk"

API = "https://api.scryfall.com"
COLLECTION_URL = f"{API}/cards/collection"
SEARCH_URL = f"{API}/cards/search"
USER_AGENT = "magic-scrap/1.0 (https://github.com/local/magic-scrap)"

# Layouts that are not cards you put in a deck.
SKIP_LAYOUTS = {"art_series", "token", "double_faced_token", "emblem", "vanguard", "scheme", "planar"}
IMAGE_SIZES = ("small", "normal", "large", "art_crop", "png")

# Deck roles derived from Scryfall Tagger oracle tags: role -> (tags to include, tags to subtract).
# Each tag includes all of its descendant tags.
ROLE_TAGS: dict[str, tuple[list[str], list[str]]] = {
    "ramp": (["ramp"], []),
    "draw": (["draw"], ["loot", "rummage", "loot to library", "rummage to library", "loot to exile"]),
    "removal": (["removal"], ["sweeper"]),
    "wipe": (["sweeper"], []),
    "tutor": (["tutor"], ["tutor-land"]),
    "counter": (["counterspell"], []),
    "protection": (["protection"], []),
    "recursion": (["recursion"], []),
}

# Fallback when the role tags have not been synced yet.
ROLE_PATTERNS: dict[str, re.Pattern[str]] = {
    "ramp": re.compile(r"\badd \{|\badd (?:one|two|three) mana|search your library for (?:up to \w+ )?(?:a |two )?basic land|put (?:a|that) land card onto the battlefield", re.I),
    "draw": re.compile(r"\bdraws? (?:a|two|three|four|x|\w+) cards?|draws? cards equal", re.I),
    "removal": re.compile(r"(?:destroy|exile) (?:target|another target|up to one target)|deals? (?:\d+|x) damage to (?:any|target)|return target (?:nonland )?(?:creature|permanent)[^.]*to its owner's hand", re.I),
    "wipe": re.compile(r"(?:destroy|exile) all (?:other )?(?:creatures|nonland permanents|permanents|artifacts|enchantments)|each creature gets -|deals? \d+ damage to each creature", re.I),
    "tutor": re.compile(r"search your library for (?:a|an|up to \w+) (?!basic land|land)", re.I),
    "counter": re.compile(r"\bcounter target", re.I),
    "protection": re.compile(r"\b(?:hexproof|indestructible|protection from|phase out|phases out)\b", re.I),
    "recursion": re.compile(r"return [^.]*from your graveyard", re.I),
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS cards (
    id TEXT PRIMARY KEY,
    oracle_id TEXT,
    name TEXT NOT NULL,
    k_name TEXT,
    k_front TEXT,
    lang TEXT,
    layout TEXT,
    mana_cost TEXT,
    cmc REAL,
    type_line TEXT,
    oracle_text TEXT,
    power TEXT,
    toughness TEXT,
    loyalty TEXT,
    defense TEXT,
    colors TEXT,
    color_identity TEXT,
    produced_mana TEXT,
    keywords TEXT,
    legalities TEXT,
    legal_commander TEXT,
    game_changer INTEGER,
    edhrec_rank INTEGER,
    rarity TEXT,
    set_code TEXT,
    set_name TEXT,
    collector_number TEXT,
    released_at TEXT,
    artist TEXT,
    price_usd REAL,
    price_usd_foil REAL,
    price_eur REAL,
    image_uris TEXT,
    faces TEXT,
    scryfall_uri TEXT,
    is_default INTEGER NOT NULL DEFAULT 0,
    source TEXT,
    fetched_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_cards_oracle ON cards(oracle_id);
CREATE INDEX IF NOT EXISTS idx_cards_kname ON cards(k_name);
CREATE INDEX IF NOT EXISTS idx_cards_kfront ON cards(k_front);
CREATE INDEX IF NOT EXISTS idx_cards_set ON cards(set_code, collector_number);
CREATE INDEX IF NOT EXISTS idx_cards_default ON cards(is_default, edhrec_rank);
CREATE TABLE IF NOT EXISTS symbols (
    symbol TEXT PRIMARY KEY,
    svg_uri TEXT,
    file TEXT,
    english TEXT,
    represents_mana INTEGER,
    mana_value REAL,
    colors TEXT,
    hybrid INTEGER,
    phyrexian INTEGER
);
CREATE TABLE IF NOT EXISTS card_roles (
    oracle_id TEXT NOT NULL,
    role TEXT NOT NULL,
    PRIMARY KEY (oracle_id, role)
);
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT
);
"""

CARD_COLUMNS = (
    "id", "oracle_id", "name", "k_name", "k_front", "lang", "layout", "mana_cost", "cmc", "type_line",
    "oracle_text", "power", "toughness", "loyalty", "defense", "colors", "color_identity", "produced_mana",
    "keywords", "legalities", "legal_commander", "game_changer", "edhrec_rank", "rarity", "set_code",
    "set_name", "collector_number", "released_at", "artist", "price_usd", "price_usd_foil", "price_eur",
    "image_uris", "faces", "scryfall_uri", "source", "fetched_at",
)
_UPSERT_SQL = (
    f"INSERT INTO cards ({', '.join(CARD_COLUMNS)}, is_default) VALUES ({', '.join('?' * len(CARD_COLUMNS))}, ?) "
    f"ON CONFLICT(id) DO UPDATE SET {', '.join(f'{c}=excluded.{c}' for c in CARD_COLUMNS if c != 'id')}"
)

COLOR_ORDER = "WUBRG"


# ---------------------------------------------------------------- database


def connect(path: Path | None = None) -> sqlite3.Connection:
    """Open (and create if needed) the card database. One connection per thread."""
    path = path or DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.executescript(SCHEMA)
    return conn


def get_meta(conn: sqlite3.Connection, key: str, default: str | None = None) -> str | None:
    row = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def set_meta(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute("INSERT INTO meta(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))


def name_key(name: str) -> str:
    """Accent- and case-insensitive lookup key ('Lim-Dûl's Vault' -> "lim-dul's vault")."""
    folded = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"\s+", " ", folded.replace("\u2019", "'")).strip().lower()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _price(value: Any) -> float | None:
    try:
        return float(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _sort_colors(colors: Iterable[str]) -> str:
    return "".join(sorted(set(colors), key=lambda c: COLOR_ORDER.index(c) if c in COLOR_ORDER else 9))


def _images(uris: dict[str, str] | None) -> dict[str, str]:
    return {k: uris[k] for k in IMAGE_SIZES if uris and uris.get(k)}


def to_record(card: dict[str, Any]) -> dict[str, Any]:
    """Flatten a Scryfall card object into a `cards` row (faces and images kept as JSON)."""
    raw_faces = card.get("card_faces") or []
    first = raw_faces[0] if raw_faces else {}
    faces = [
        {
            "name": f.get("name", ""),
            "mana_cost": f.get("mana_cost", ""),
            "type_line": f.get("type_line", ""),
            "oracle_text": f.get("oracle_text", ""),
            "power": f.get("power"),
            "toughness": f.get("toughness"),
            "loyalty": f.get("loyalty"),
            "defense": f.get("defense"),
            "colors": _sort_colors(f.get("colors") or []),
            "image_uris": _images(f.get("image_uris")),
        }
        for f in raw_faces
    ]
    oracle_text = card.get("oracle_text")
    if oracle_text is None:
        oracle_text = "\n\n".join(f["oracle_text"] for f in faces if f["oracle_text"])
    colors = card.get("colors")
    if colors is None:
        colors = [c for f in raw_faces for c in (f.get("colors") or [])]
    prices = card.get("prices") or {}
    legalities = card.get("legalities") or {}
    name = card["name"]
    return {
        "id": card["id"],
        "oracle_id": card.get("oracle_id") or first.get("oracle_id") or card["id"],
        "name": name,
        "k_name": name_key(name),
        "k_front": name_key(name.split(" // ", 1)[0]),
        "lang": card.get("lang", "en"),
        "layout": card.get("layout", ""),
        "mana_cost": card.get("mana_cost") if card.get("mana_cost") is not None else first.get("mana_cost", ""),
        "cmc": card.get("cmc", first.get("cmc", 0)) or 0,
        "type_line": card.get("type_line") or " // ".join(f["type_line"] for f in faces),
        "oracle_text": oracle_text,
        "power": card.get("power", first.get("power")),
        "toughness": card.get("toughness", first.get("toughness")),
        "loyalty": card.get("loyalty", first.get("loyalty")),
        "defense": card.get("defense", first.get("defense")),
        "colors": _sort_colors(colors),
        "color_identity": _sort_colors(card.get("color_identity") or []),
        "produced_mana": _sort_colors(card.get("produced_mana") or []),
        "keywords": json.dumps(card.get("keywords") or []),
        "legalities": json.dumps(legalities),
        "legal_commander": legalities.get("commander", ""),
        "game_changer": 1 if card.get("game_changer") else 0,
        "edhrec_rank": card.get("edhrec_rank"),
        "rarity": card.get("rarity", ""),
        "set_code": card.get("set", ""),
        "set_name": card.get("set_name", ""),
        "collector_number": card.get("collector_number", ""),
        "released_at": card.get("released_at", ""),
        "artist": card.get("artist") or first.get("artist", ""),
        "price_usd": _price(prices.get("usd")),
        "price_usd_foil": _price(prices.get("usd_foil")) or _price(prices.get("usd_etched")),
        "price_eur": _price(prices.get("eur")),
        "image_uris": json.dumps(_images(card.get("image_uris")) or (faces[0]["image_uris"] if faces else {})),
        "faces": json.dumps(faces),
        "scryfall_uri": (card.get("scryfall_uri") or "").split("?")[0],
    }


def _row_values(rec: dict[str, Any], is_default: int) -> tuple[Any, ...]:
    return tuple(rec.get(c) for c in CARD_COLUMNS) + (is_default,)


def store_cards(conn: sqlite3.Connection, cards: Iterable[dict[str, Any]], source: str = "api") -> list[str]:
    """Upsert Scryfall card objects; the first printing seen of an oracle card becomes its default."""
    ids: list[str] = []
    now = _now()
    for card in cards:
        if card.get("object") != "card" or card.get("layout") in SKIP_LAYOUTS:
            continue
        rec = to_record(card)
        rec["source"], rec["fetched_at"] = source, now
        has_default = conn.execute(
            "SELECT 1 FROM cards WHERE oracle_id=? AND is_default=1 AND id<>?", (rec["oracle_id"], rec["id"])
        ).fetchone()
        current = conn.execute("SELECT is_default FROM cards WHERE id=?", (rec["id"],)).fetchone()
        is_default = current["is_default"] if current else (0 if has_default else 1)
        conn.execute(_UPSERT_SQL, _row_values(rec, is_default))
        ids.append(rec["id"])
    conn.commit()
    return ids


# ---------------------------------------------------------------- HTTP

_api_lock = threading.Lock()
_last_api_call = 0.0


def _api(url: str, payload: dict[str, Any] | None = None, timeout: int = 30) -> dict[str, Any]:
    """Call the Scryfall API (<= 10 requests/s, retry on 429). Raises HTTPError on 404 etc."""
    global _last_api_call
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    for attempt in range(4):
        with _api_lock:
            wait = 0.1 - (time.monotonic() - _last_api_call)
            if wait > 0:
                time.sleep(wait)
            _last_api_call = time.monotonic()
        try:
            with urlopen(Request(url, data=data, headers=headers), timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except HTTPError as exc:
            if exc.code == 429 and attempt < 3:
                time.sleep(1 + attempt)
                continue
            raise
    raise RuntimeError("unreachable")


def _download(url: str, dest: Path, progress: Callable[[int, int], None] | None = None, timeout: int = 60) -> Path:
    """Stream a file to `dest` atomically."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(f".{dest.name}.{threading.get_ident()}.part")
    req = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
    with urlopen(req, timeout=timeout) as resp, tmp.open("wb") as fh:
        total = int(resp.headers.get("Content-Length") or 0)
        done = 0
        while chunk := resp.read(1 << 16):
            fh.write(chunk)
            done += len(chunk)
            if progress:
                progress(done, total)
    tmp.replace(dest)
    return dest


# ---------------------------------------------------------------- bulk sync


def _bulk_entry(kind: str) -> dict[str, Any]:
    listing = _api(f"{API}/bulk-data")
    for entry in listing.get("data", []):
        if entry.get("type") == kind:
            return entry
    raise RuntimeError(f"Scryfall bulk type {kind!r} not found")


def _bulk_url(entry: dict[str, Any]) -> str:
    return entry.get("jsonl_download_uri") or entry.get("download_uri") or ""


def _iter_bulk(path: Path) -> Iterable[dict[str, Any]]:
    """Yield objects from a bulk file: JSON Lines or a JSON array, gzipped or not."""
    with path.open("rb") as probe:
        gz = probe.read(2) == b"\x1f\x8b"
    opener = gzip.open if gz else open
    with opener(path, "rt", encoding="utf-8") as fh:
        first = fh.read(1)
        while first and first.isspace():
            first = fh.read(1)
        if first == "[":
            yield from json.loads(first + fh.read())
            return
        line = first + fh.readline()
        while line:
            line = line.strip().rstrip(",")
            if line:
                yield json.loads(line)
            line = fh.readline()


def sync_cards(conn: sqlite3.Connection, force: bool = False, log: Callable[[str], None] = print) -> int:
    """Load Scryfall's Oracle Cards bulk file (one recognizable printing per card) into the DB."""
    entry = _bulk_entry("oracle_cards")
    if not force and get_meta(conn, "bulk_updated_at") == entry["updated_at"]:
        log(f"Cards already at the latest bulk ({entry['updated_at']})")
        return 0
    url = _bulk_url(entry)
    dest = BULK_DIR / ("oracle-cards" + ("".join(Path(url).suffixes[-2:]) or ".json"))
    log(f"Downloading {url}")
    last = [0.0]

    def progress(done: int, total: int) -> None:
        if time.monotonic() - last[0] > 1:
            last[0] = time.monotonic()
            log(f"  {done / 1e6:.1f} MB" + (f" of {total / 1e6:.1f} MB" if total else ""))

    _download(url, dest, progress=progress, timeout=120)
    log("Loading cards into the database")
    now = _now()
    count = 0
    batch: list[tuple[Any, ...]] = []
    conn.execute("UPDATE cards SET is_default=0")
    for card in _iter_bulk(dest):
        if card.get("object") != "card" or card.get("layout") in SKIP_LAYOUTS:
            continue
        rec = to_record(card)
        rec["source"], rec["fetched_at"] = "bulk", now
        batch.append(_row_values(rec, 1))
        if len(batch) >= 2000:
            conn.executemany(_UPSERT_SQL, batch)
            conn.executemany("UPDATE cards SET is_default=1 WHERE id=?", [(b[0],) for b in batch])
            count += len(batch)
            batch.clear()
            log(f"  {count} cards")
    if batch:
        conn.executemany(_UPSERT_SQL, batch)
        conn.executemany("UPDATE cards SET is_default=1 WHERE id=?", [(b[0],) for b in batch])
        count += len(batch)
    # Cards fetched from the API that are not in the bulk file keep one default printing.
    conn.execute(
        "UPDATE cards SET is_default=1 WHERE id IN "
        "(SELECT MIN(id) FROM cards GROUP BY oracle_id HAVING MAX(is_default)=0)"
    )
    set_meta(conn, "bulk_updated_at", entry["updated_at"])
    set_meta(conn, "bulk_count", str(count))
    conn.commit()
    log(f"Stored {count} cards")
    return count


def sync_symbols(conn: sqlite3.Connection, log: Callable[[str], None] = print) -> int:
    """Store Scryfall's symbology and download every symbol SVG."""
    data = _api(f"{API}/symbology").get("data", [])
    SYMBOL_DIR.mkdir(parents=True, exist_ok=True)
    rows = []
    for sym in data:
        uri = sym.get("svg_uri") or ""
        file = uri.rsplit("/", 1)[-1] if uri else ""
        rows.append(
            (
                sym["symbol"], uri, file, sym.get("english", ""), 1 if sym.get("represents_mana") else 0,
                sym.get("mana_value") or sym.get("cmc") or 0, "".join(sym.get("colors") or []),
                1 if sym.get("hybrid") else 0, 1 if sym.get("phyrexian") else 0,
            )
        )
    conn.executemany(
        "INSERT INTO symbols VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(symbol) DO UPDATE SET "
        "svg_uri=excluded.svg_uri, file=excluded.file, english=excluded.english, represents_mana=excluded.represents_mana, "
        "mana_value=excluded.mana_value, colors=excluded.colors, hybrid=excluded.hybrid, phyrexian=excluded.phyrexian",
        rows,
    )
    conn.commit()

    def fetch(row: tuple[Any, ...]) -> None:
        dest = SYMBOL_DIR / row[2]
        if row[1] and row[2] and not dest.exists():
            _download(row[1], dest)

    with ThreadPoolExecutor(8) as pool:
        list(pool.map(fetch, rows))
    log(f"Stored {len(rows)} symbols")
    return len(rows)


def sync_roles(conn: sqlite3.Connection, log: Callable[[str], None] = print) -> int:
    """Derive deck roles (ramp, draw, removal, ...) from Scryfall Tagger's oracle tags bulk file."""
    entry = _bulk_entry("oracle_tags")
    dest = BULK_DIR / "oracle-tags.jsonl.gz"
    log(f"Downloading {_bulk_url(entry)}")
    _download(_bulk_url(entry), dest, timeout=120)
    tags: dict[str, dict[str, Any]] = {}
    by_label: dict[str, str] = {}
    for tag in _iter_bulk(dest):
        tags[tag["id"]] = tag
        by_label[tag.get("label", "")] = tag["id"]
        by_label[tag.get("slug", "")] = tag["id"]

    def closure(labels: list[str]) -> set[str]:
        oracle_ids: set[str] = set()
        stack = [by_label[label] for label in labels if label in by_label]
        seen: set[str] = set()
        while stack:
            tag = tags.get(stack.pop())
            if not tag or tag["id"] in seen:
                continue
            seen.add(tag["id"])
            oracle_ids.update(t["oracle_id"] for t in tag.get("taggings") or [] if t.get("oracle_id"))
            stack.extend(tag.get("child_ids") or [])
        return oracle_ids

    rows = []
    for role, (include, exclude) in ROLE_TAGS.items():
        ids = closure(include) - closure(exclude)
        rows.extend((oid, role) for oid in ids)
        log(f"  {role}: {len(ids)} cards")
    conn.execute("DELETE FROM card_roles")
    conn.executemany("INSERT OR IGNORE INTO card_roles VALUES (?, ?)", rows)
    set_meta(conn, "roles_updated_at", entry["updated_at"])
    conn.commit()
    return len(rows)


def sync_all(force: bool = False, log: Callable[[str], None] = print, roles: bool = True) -> None:
    conn = connect()
    try:
        sync_cards(conn, force=force, log=log)
        sync_symbols(conn, log=log)
        if roles:
            sync_roles(conn, log=log)
    finally:
        conn.close()


# ---------------------------------------------------------------- lookups


def _fetch_rows(conn: sqlite3.Connection, ids: list[str]) -> dict[str, sqlite3.Row]:
    out: dict[str, sqlite3.Row] = {}
    for i in range(0, len(ids), 500):
        chunk = ids[i : i + 500]
        q = f"SELECT * FROM cards WHERE id IN ({','.join('?' * len(chunk))})"
        out.update({r["id"]: r for r in conn.execute(q, chunk)})
    return out


def lookup_name(conn: sqlite3.Connection, name: str) -> sqlite3.Row | None:
    """Default printing for a card name (full name, front face, or accent-insensitive)."""
    key = name_key(name)
    return conn.execute(
        "SELECT * FROM cards WHERE k_name=? OR k_front=? ORDER BY is_default DESC, (k_name=?) DESC, released_at DESC LIMIT 1",
        (key, key, key),
    ).fetchone()


def lookup_print(conn: sqlite3.Connection, set_code: str, number: str) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM cards WHERE set_code=? AND collector_number=? LIMIT 1", (set_code.lower(), number)
    ).fetchone()


def fetch_collection(conn: sqlite3.Connection, identifiers: list[dict[str, str]]) -> tuple[list[str], list[dict[str, str]]]:
    """POST /cards/collection (75 per request); store hits. Returns (stored ids, not_found identifiers)."""
    ids: list[str] = []
    missing: list[dict[str, str]] = []
    for i in range(0, len(identifiers), 75):
        data = _api(COLLECTION_URL, {"identifiers": identifiers[i : i + 75]})
        ids += store_cards(conn, data.get("data", []), source="api")
        missing += data.get("not_found", [])
    return ids, missing


def fetch_named(conn: sqlite3.Connection, name: str, fuzzy: bool = True) -> sqlite3.Row | None:
    """GET /cards/named (fuzzy by default) and store the hit."""
    try:
        card = _api(f"{API}/cards/named?{urlencode({'fuzzy' if fuzzy else 'exact': name})}")
    except HTTPError as exc:
        if exc.code == 404:
            return None
        raise
    ids = store_cards(conn, [card])
    return _fetch_rows(conn, ids).get(ids[0]) if ids else None


def resolve_names(conn: sqlite3.Connection, names: Iterable[str], fetch_missing: bool = True, fuzzy: bool = True) -> dict[str, sqlite3.Row]:
    """Map each name to its default card row; names not cached are fetched from the API and stored."""
    out: dict[str, sqlite3.Row] = {}
    unique = list(dict.fromkeys(n.strip() for n in names if n and n.strip()))
    missing = []
    for name in unique:
        row = lookup_name(conn, name)
        if row:
            out[name] = row
        else:
            missing.append(name)
    if missing and fetch_missing:
        # The collection endpoint matches exact names; DFC/split cards by their front face work too.
        _, not_found = fetch_collection(conn, [{"name": n.split(" // ", 1)[0]} for n in missing])
        for name in missing:
            row = lookup_name(conn, name)
            if row:
                out[name] = row
        if fuzzy:
            lost = {name_key(nf.get("name", "")) for nf in not_found}
            for name in missing:
                if name not in out and name_key(name.split(" // ", 1)[0]) in lost:
                    row = fetch_named(conn, name)
                    if row:
                        out[name] = row
    return out


def resolve_prints(conn: sqlite3.Connection, prints: Iterable[tuple[str, str]], fetch_missing: bool = True) -> dict[tuple[str, str], sqlite3.Row]:
    """Map (set code, collector number) to a stored printing, fetching missing ones."""
    out: dict[tuple[str, str], sqlite3.Row] = {}
    missing = []
    for set_code, number in dict.fromkeys((s.lower(), n) for s, n in prints):
        row = lookup_print(conn, set_code, number)
        if row:
            out[(set_code, number)] = row
        else:
            missing.append((set_code, number))
    if missing and fetch_missing:
        fetch_collection(conn, [{"set": s, "collector_number": n} for s, n in missing])
        for key in missing:
            row = lookup_print(conn, *key)
            if row:
                out[key] = row
    return out


def printings(conn: sqlite3.Connection, oracle_id: str, refresh_days: int = 7) -> list[sqlite3.Row]:
    """Every English paper printing of a card (fetched once a week, newest first)."""
    stamp = get_meta(conn, f"prints:{oracle_id}")
    fresh = stamp and (time.time() - float(stamp)) < refresh_days * 86400
    if not fresh:
        url = f"{SEARCH_URL}?{urlencode({'q': f'oracleid:{oracle_id} game:paper', 'unique': 'prints', 'order': 'released', 'dir': 'desc'})}"
        pages = 0
        try:
            while url and pages < 4:
                data = _api(url)
                store_cards(conn, data.get("data", []), source="print")
                url = data.get("next_page") if data.get("has_more") else None
                pages += 1
            set_meta(conn, f"prints:{oracle_id}", str(time.time()))
            conn.commit()
        except HTTPError as exc:
            if exc.code != 404:
                raise
    return conn.execute(
        "SELECT * FROM cards WHERE oracle_id=? ORDER BY released_at DESC, set_code, collector_number", (oracle_id,)
    ).fetchall()


# ---------------------------------------------------------------- roles & serialization


def roles_for(conn: sqlite3.Connection, rows: Iterable[sqlite3.Row]) -> dict[str, list[str]]:
    """oracle_id -> deck roles, from synced tags or (if never synced) oracle-text patterns."""
    rows = list(rows)
    oracle_ids = list({r["oracle_id"] for r in rows})
    out: dict[str, list[str]] = {oid: [] for oid in oracle_ids}
    if get_meta(conn, "roles_updated_at"):
        for i in range(0, len(oracle_ids), 500):
            chunk = oracle_ids[i : i + 500]
            q = f"SELECT oracle_id, role FROM card_roles WHERE oracle_id IN ({','.join('?' * len(chunk))})"
            for r in conn.execute(q, chunk):
                out[r["oracle_id"]].append(r["role"])
    else:
        for row in rows:
            text = row["oracle_text"] or ""
            out[row["oracle_id"]] = [role for role, pat in ROLE_PATTERNS.items() if pat.search(text)]
    order = list(ROLE_TAGS)
    return {k: sorted(set(v), key=order.index) for k, v in out.items()}


def serialize(row: sqlite3.Row, roles: list[str] | None = None) -> dict[str, Any]:
    """JSON-friendly card: Scryfall notation kept verbatim in mana_cost / oracle_text."""
    faces = json.loads(row["faces"] or "[]")
    image_uris = json.loads(row["image_uris"] or "{}")
    face_images = [bool(f.get("image_uris")) for f in faces]
    return {
        "id": row["id"],
        "oracle_id": row["oracle_id"],
        "name": row["name"],
        "layout": row["layout"],
        "mana_cost": row["mana_cost"] or "",
        "cmc": row["cmc"] or 0,
        "type_line": row["type_line"] or "",
        "oracle_text": row["oracle_text"] or "",
        "power": row["power"],
        "toughness": row["toughness"],
        "loyalty": row["loyalty"],
        "defense": row["defense"],
        "colors": row["colors"] or "",
        "color_identity": row["color_identity"] or "",
        "produced_mana": row["produced_mana"] or "",
        "keywords": json.loads(row["keywords"] or "[]"),
        "legal_commander": row["legal_commander"] or "",
        "game_changer": bool(row["game_changer"]),
        "edhrec_rank": row["edhrec_rank"],
        "rarity": row["rarity"] or "",
        "set": row["set_code"] or "",
        "set_name": row["set_name"] or "",
        "collector_number": row["collector_number"] or "",
        "released_at": row["released_at"] or "",
        "artist": row["artist"] or "",
        "prices": {"usd": row["price_usd"], "usd_foil": row["price_usd_foil"], "eur": row["price_eur"]},
        "scryfall_uri": row["scryfall_uri"] or "",
        "faces": [{k: v for k, v in f.items() if k != "image_uris"} for f in faces],
        "image_faces": max(1, sum(face_images)) if any(face_images) else 1,
        "has_image": bool(image_uris) or any(face_images),
        "roles": roles or [],
    }


def serialize_rows(conn: sqlite3.Connection, rows: Iterable[sqlite3.Row]) -> list[dict[str, Any]]:
    rows = list(rows)
    roles = roles_for(conn, rows)
    return [serialize(r, roles.get(r["oracle_id"])) for r in rows]


def cards_by_ids(conn: sqlite3.Connection, ids: list[str]) -> dict[str, dict[str, Any]]:
    rows = _fetch_rows(conn, list(dict.fromkeys(ids)))
    roles = roles_for(conn, rows.values())
    return {cid: serialize(r, roles.get(r["oracle_id"])) for cid, r in rows.items()}


# ---------------------------------------------------------------- images


def image_url(row: sqlite3.Row, face: int = 0, size: str = "normal") -> str:
    faces = json.loads(row["faces"] or "[]")
    if 0 <= face < len(faces) and faces[face].get("image_uris"):
        uris = faces[face]["image_uris"]
    else:
        uris = json.loads(row["image_uris"] or "{}")
    return uris.get(size) or uris.get("normal") or uris.get("large") or ""


def image_path(card_id: str, face: int = 0, size: str = "normal") -> Path | None:
    """Where a card image is cached (it may not exist yet)."""
    if size not in IMAGE_SIZES or not re.fullmatch(r"[0-9a-f-]{36}", card_id):
        return None
    ext = "png" if size == "png" else "jpg"
    return IMAGE_DIR / size / card_id[:2] / f"{card_id}-{face}.{ext}"


def image_file(conn: sqlite3.Connection, card_id: str, face: int = 0, size: str = "normal", download: bool = True) -> tuple[Path | None, str]:
    """Local cached image path and the CDN URL it comes from. With download=False only the URL is
    returned for images not cached yet (the caller can fetch it later with `cache_image`)."""
    size = size if size in IMAGE_SIZES else "normal"
    dest = image_path(card_id, face, size)
    if dest is None:
        return None, ""
    if dest.exists():
        return dest, ""
    row = conn.execute("SELECT faces, image_uris FROM cards WHERE id=?", (card_id,)).fetchone()
    url = image_url(row, face, size) if row else ""
    if not url or not download:
        return None, url
    return cache_image(url, dest), url


def cache_image(url: str, dest: Path) -> Path | None:
    try:
        return dest if dest.exists() else _download(url, dest)
    except OSError:
        return None


def prefetch_images(ids: Iterable[str], sizes: tuple[str, ...] = ("normal",), log: Callable[[str], None] = print) -> int:
    jobs = []
    conn = connect()
    for cid in dict.fromkeys(ids):
        row = conn.execute("SELECT faces FROM cards WHERE id=?", (cid,)).fetchone()
        if not row:
            continue
        n_faces = max(1, sum(1 for f in json.loads(row["faces"] or "[]") if f.get("image_uris")))
        jobs += [(cid, face, size) for face in range(n_faces) for size in sizes]
    conn.close()
    local = threading.local()

    def fetch(job: tuple[str, int, str]) -> bool:
        if not hasattr(local, "conn"):
            local.conn = connect()
        path, _ = image_file(local.conn, *job)
        return path is not None

    with ThreadPoolExecutor(8) as pool:
        ok = sum(pool.map(fetch, jobs))
    log(f"{ok}/{len(jobs)} images cached in {IMAGE_DIR}")
    return ok


# ---------------------------------------------------------------- search

COLOR_WORDS = {
    "white": "W", "blue": "U", "black": "B", "red": "R", "green": "G", "colorless": "", "c": "",
    "azorius": "WU", "dimir": "UB", "rakdos": "BR", "gruul": "RG", "selesnya": "GW", "orzhov": "WB",
    "izzet": "UR", "golgari": "BG", "boros": "RW", "simic": "GU", "esper": "WUB", "grixis": "UBR",
    "jund": "BRG", "naya": "RGW", "bant": "GWU", "abzan": "WBG", "jeskai": "URW", "sultai": "BGU",
    "mardu": "RWB", "temur": "GUR", "wubrg": "WUBRG", "fivecolor": "WUBRG",
}
RARITY = {"c": "common", "u": "uncommon", "r": "rare", "m": "mythic", "s": "special", "b": "bonus"}
NUM_OPS = {":": "=", "=": "=", "!=": "<>", "<": "<", ">": ">", "<=": "<=", ">=": ">="}
TOKEN_RE = re.compile(r'-?[\w.]+(?:!=|<=|>=|[:=<>])"[^"]*"|-?"[^"]*"|\S+')
TERM_RE = re.compile(r"^(-?)([a-zA-Z]+)(!=|<=|>=|[:=<>])(.*)$")


def _colors_arg(value: str) -> str | None:
    v = value.lower()
    if v in COLOR_WORDS:
        return COLOR_WORDS[v]
    if re.fullmatch(r"[wubrg]+", v):
        return v.upper()
    return None


def _color_clause(col: str, op: str, colors: str, identity: bool) -> tuple[str, list[Any]]:
    """SQL for colors/identity comparisons. `colors` is a set of WUBRG letters."""
    has = [f"instr({col}, ?) > 0" for _ in colors]
    lacks = [f"instr({col}, ?) = 0" for c in COLOR_ORDER if c not in colors]
    lacks_args = [c for c in COLOR_ORDER if c not in colors]
    if op == ":" and identity or op == "<=":  # subset (how commander identity works)
        return "(" + " AND ".join(lacks or ["1"]) + ")", lacks_args
    if op in (":", ">="):  # superset
        return "(" + " AND ".join(has or ["1"]) + ")", list(colors)
    if op == "=":
        return "(" + " AND ".join(has + lacks or ["1"]) + ")", list(colors) + lacks_args
    if op == "<":
        return f"(({' AND '.join(lacks or ['1'])}) AND length({col}) < ?)", lacks_args + [len(colors)]
    if op == ">":
        return f"(({' AND '.join(has or ['1'])}) AND length({col}) > ?)", list(colors) + [len(colors)]
    return "1", []


def parse_query(q: str) -> tuple[list[str], list[Any]]:
    """Translate a subset of Scryfall search syntax to SQL clauses over `cards`.

    Supported: bare words / "quoted" (name), t: o: c: id:/ci: mv/cmc pow tou loy r: s:/set: kw: is:commander
    is:gc is:partner role: usd eur f:/legal: name:, with `-` negation and : = != < > <= >= operators.
    """
    clauses: list[str] = []
    args: list[Any] = []
    for tok in TOKEN_RE.findall(q or ""):
        m = TERM_RE.match(tok)
        neg = False
        clause, cargs = "", []
        if m:
            neg, key, op, val = m.group(1) == "-", m.group(2).lower(), m.group(3), m.group(4).strip('"')
            like = f"%{val}%"
            if key in ("t", "type"):
                clause, cargs = "COALESCE(type_line,'') LIKE ?", [like]
            elif key in ("o", "oracle", "text"):
                clause, cargs = "COALESCE(oracle_text,'') LIKE ?", [like]
            elif key in ("name", "n"):
                clause, cargs = "name LIKE ?", [like]
            elif key in ("c", "color", "colors", "id", "ci", "identity", "commander"):
                if val.lower() in ("m", "multi", "multicolor"):
                    col = "color_identity" if key not in ("c", "color", "colors") else "colors"
                    clause, cargs = f"length(COALESCE({col},'')) > 1", []
                else:
                    colors = _colors_arg(val)
                    if colors is None:
                        continue
                    identity = key not in ("c", "color", "colors")
                    col = "COALESCE(color_identity,'')" if identity else "COALESCE(colors,'')"
                    if colors == "" and op in (":", "="):
                        clause, cargs = f"{col} = ''", []
                    else:
                        clause, cargs = _color_clause(col, op, colors, identity)
            elif key in ("mv", "cmc", "manavalue", "pow", "power", "tou", "toughness", "loy", "loyalty", "usd", "eur"):
                col = {
                    "mv": "cmc", "cmc": "cmc", "manavalue": "cmc", "pow": "power", "power": "power",
                    "tou": "toughness", "toughness": "toughness", "loy": "loyalty", "loyalty": "loyalty",
                    "usd": "price_usd", "eur": "price_eur",
                }[key]
                try:
                    num = float(val)
                except ValueError:
                    continue
                expr = col if col in ("cmc", "price_usd", "price_eur") else f"CAST(NULLIF({col}, '') AS REAL)"
                clause, cargs = f"{expr} {NUM_OPS[op]} ?", [num]
            elif key in ("r", "rarity"):
                clause, cargs = "rarity = ?", [RARITY.get(val.lower(), val.lower())]
            elif key in ("s", "set", "e", "edition"):
                clause, cargs = "set_code = ?", [val.lower()]
            elif key in ("kw", "keyword"):
                clause, cargs = "keywords LIKE ?", [f'%"{val}%']
            elif key in ("role", "tag", "otag"):
                clause, cargs = "oracle_id IN (SELECT oracle_id FROM card_roles WHERE role = ?)", [val.lower()]
            elif key in ("f", "format", "legal"):
                if not re.fullmatch(r"\w+", val):
                    continue
                clause, cargs = f"json_extract(legalities, '$.{val.lower()}') = 'legal'", []
            elif key == "is":
                v = val.lower()
                if v == "commander":
                    clause = "((type_line LIKE '%Legendary%' AND type_line LIKE '%Creature%') OR oracle_text LIKE '%can be your commander%')"
                elif v in ("gc", "gamechanger"):
                    clause = "game_changer = 1"
                elif v == "partner":
                    clause = "keywords LIKE '%Partner%'"
                elif v in ("dfc", "mdfc", "transform"):
                    clause = "faces LIKE '%image_uris\": {\"%'"
                else:
                    continue
            else:
                m = None
        if not m:
            neg = tok.startswith("-") and len(tok) > 1
            word = tok[1:] if neg else tok
            word = word.strip('"')
            if not word:
                continue
            clause, cargs = "(name LIKE ? OR k_name LIKE ?)", [f"%{word}%", f"%{name_key(word)}%"]
        clauses.append(f"NOT ({clause})" if neg else clause)
        args.extend(cargs)
    return clauses, args


ORDERS = {
    "edhrec": "edhrec_rank IS NULL, edhrec_rank, name",
    "name": "name",
    "cmc": "cmc, name",
    "usd": "price_usd IS NULL, price_usd DESC, name",
    "released": "released_at DESC, name",
}


def search_local(
    conn: sqlite3.Connection,
    q: str,
    identity: str | None = None,
    legal: bool = True,
    order: str = "edhrec",
    limit: int = 60,
    offset: int = 0,
) -> tuple[list[sqlite3.Row], int]:
    clauses, args = parse_query(q)
    clauses.insert(0, "is_default = 1")
    if identity is not None:
        allowed = set(identity.upper())
        lacks = [c for c in COLOR_ORDER if c not in allowed]
        clauses += [f"instr(COALESCE(color_identity,''), ?) = 0" for _ in lacks]
        args += lacks
    if legal:
        clauses.append("legal_commander = 'legal'")
    where = " AND ".join(clauses)
    total = conn.execute(f"SELECT COUNT(*) FROM cards WHERE {where}", args).fetchone()[0]
    rows = conn.execute(
        f"SELECT * FROM cards WHERE {where} ORDER BY {ORDERS.get(order, ORDERS['edhrec'])} LIMIT ? OFFSET ?",
        args + [limit, offset],
    ).fetchall()
    return rows, total


def search_online(
    conn: sqlite3.Connection, q: str, identity: str | None = None, legal: bool = True, order: str = "edhrec", page: int = 1
) -> tuple[list[sqlite3.Row], int]:
    """Full Scryfall syntax through /cards/search; results are cached in the DB."""
    query = q.strip()
    if identity is not None:
        query += f" id<={identity.lower() or 'c'}"
    if legal:
        query += " f:commander"
    params = {"q": query, "order": order if order in ("edhrec", "name", "cmc", "usd", "released") else "edhrec", "page": page}
    try:
        data = _api(f"{SEARCH_URL}?{urlencode(params)}")
    except HTTPError as exc:
        if exc.code in (400, 404):
            return [], 0
        raise
    ids = store_cards(conn, data.get("data", []))
    rows = _fetch_rows(conn, ids)
    return [rows[i] for i in ids if i in rows], int(data.get("total_cards") or len(ids))


def status(conn: sqlite3.Connection) -> dict[str, Any]:
    image_files = list(IMAGE_DIR.rglob("*.*")) if IMAGE_DIR.exists() else []
    return {
        "db_path": str(DB_PATH),
        "cards": conn.execute("SELECT COUNT(*) FROM cards WHERE is_default=1").fetchone()[0],
        "printings": conn.execute("SELECT COUNT(*) FROM cards").fetchone()[0],
        "bulk_updated_at": get_meta(conn, "bulk_updated_at"),
        "roles_updated_at": get_meta(conn, "roles_updated_at"),
        "role_tags": conn.execute("SELECT COUNT(*) FROM card_roles").fetchone()[0],
        "symbols": conn.execute("SELECT COUNT(*) FROM symbols").fetchone()[0],
        "images": len(image_files),
        "images_mb": round(sum(f.stat().st_size for f in image_files) / 1e6, 1),
    }


# ---------------------------------------------------------------- CLI


def _print_card(card: dict[str, Any]) -> None:
    print(f"{card['name']}  {card['mana_cost']}  (MV {card['cmc']:g})")
    print(card["type_line"])
    if card["faces"]:
        for face in card["faces"]:
            print(f"\n[{face['name']}] {face['mana_cost']}  {face['type_line']}")
            print(face["oracle_text"])
            if face.get("power") is not None:
                print(f"{face['power']}/{face['toughness']}")
    else:
        print(card["oracle_text"])
        if card["power"] is not None:
            print(f"{card['power']}/{card['toughness']}")
    print(
        f"\nidentity {card['color_identity'] or 'C'} · commander {card['legal_commander']}"
        f"{' · game changer' if card['game_changer'] else ''} · roles {', '.join(card['roles']) or '-'}"
    )
    print(f"{card['set'].upper()} #{card['collector_number']} · ${card['prices']['usd']} · {card['scryfall_uri']}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Local Scryfall card database.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("sync", help="Download Oracle Cards bulk, symbols and role tags")
    p.add_argument("--force", action="store_true", help="Reload cards even if the bulk file has not changed")
    p.add_argument("--no-roles", action="store_true", help="Skip the oracle tags download")
    sub.add_parser("status", help="Show what the database holds")
    p = sub.add_parser("card", help="Print one card")
    p.add_argument("name")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("csv", help="Cache every card named in a CSV's `name` column")
    p.add_argument("path", type=Path)
    p.add_argument("--images", action="store_true", help="Also download the card images")
    args = parser.parse_args()

    if args.cmd == "sync":
        sync_all(force=args.force, roles=not args.no_roles)
        return 0
    conn = connect()
    if args.cmd == "status":
        print(json.dumps(status(conn), indent=2))
    elif args.cmd == "card":
        row = resolve_names(conn, [args.name]).get(args.name.strip())
        if not row:
            print(f"Not found: {args.name}", file=sys.stderr)
            return 1
        card = serialize_rows(conn, [row])[0]
        print(json.dumps(card, ensure_ascii=False, indent=2)) if args.json else _print_card(card)
    elif args.cmd == "csv":
        with args.path.open(encoding="utf-8", newline="") as fh:
            names = [r["name"] for r in csv.DictReader(fh) if r.get("name")]
        found = resolve_names(conn, names)
        print(f"{len(found)}/{len(set(names))} cards in {DB_PATH}")
        for name in sorted(set(names) - set(found)):
            print(f"  not found: {name}")
        if args.images:
            prefetch_images([r["id"] for r in found.values()])
    return 0


if __name__ == "__main__":
    sys.exit(main())
