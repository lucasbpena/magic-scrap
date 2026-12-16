"""Deckbuilder API: card search over the local Scryfall DB, cached images/symbols, deck CRUD.

Run from the workspace root (app/start.sh does this):
    uv run --group app uvicorn app.backend.server:app --port 8765 --reload
"""

from __future__ import annotations

import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Literal

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from _shared import bookmarks, scryfall
from app.backend import decks, workspace

app = FastAPI(title="magic-scrap deckbuilder")
IMMUTABLE = {"Cache-Control": "public, max-age=31536000, immutable"}

_lgs_lock = threading.Lock()
_lgs: dict[str, Any] = {"prices": None}
_sync_state: dict[str, Any] = {"running": False, "log": [], "error": None}


def lgs_prices() -> dict[str, Any]:
    with _lgs_lock:
        if _lgs["prices"] is None:
            _lgs["prices"] = workspace.load_lgs_prices()
        return _lgs["prices"]


@contextmanager
def dbs() -> Iterator[tuple[Any, Any]]:
    cconn, dconn = scryfall.connect(), decks.connect()
    try:
        yield cconn, dconn
    finally:
        cconn.close()
        dconn.close()


def deck_or_404(cconn: Any, dconn: Any, deck_id: int) -> dict[str, Any]:
    deck = decks.load_deck(dconn, cconn, deck_id, lgs_prices())
    if deck is None:
        raise HTTPException(404, "Deck not found")
    return deck


def with_lgs(cards: list[dict[str, Any]]) -> list[dict[str, Any]]:
    prices = lgs_prices()
    return [{**c, "lgs": decks.lgs_for(prices, c["name"])} for c in cards]


# ---------------------------------------------------------------- status & sync


@app.get("/api/status")
def get_status() -> dict[str, Any]:
    with dbs() as (cconn, _):
        st = scryfall.status(cconn)
    st["lgs_prices"] = len({v["url"] for v in lgs_prices().values()})
    st["sync"] = {k: v for k, v in _sync_state.items() if k != "log"} | {"log": _sync_state["log"][-12:]}
    return st


@app.post("/api/sync")
def start_sync(force: bool = False) -> dict[str, Any]:
    if _sync_state["running"]:
        return {"started": False}

    def run() -> None:
        _sync_state.update(running=True, error=None, log=[])
        try:
            scryfall.sync_all(force=force, log=lambda line: _sync_state["log"].append(line))
        except Exception as exc:  # surfaced in /api/status
            _sync_state["error"] = str(exc)
        finally:
            _sync_state["running"] = False

    threading.Thread(target=run, daemon=True).start()
    return {"started": True}


@app.post("/api/lgs/reload")
def reload_lgs() -> dict[str, int]:
    with _lgs_lock:
        _lgs["prices"] = None
    return {"prices": len(lgs_prices())}


# ---------------------------------------------------------------- symbols & images


@app.get("/api/symbols")
def get_symbols() -> dict[str, dict[str, Any]]:
    with dbs() as (cconn, _):
        rows = cconn.execute("SELECT * FROM symbols").fetchall()
    return {
        r["symbol"]: {"url": f"/api/symbols/{r['file']}", "english": r["english"], "colors": r["colors"]}
        for r in rows
        if r["file"]
    }


@app.get("/api/symbols/{file}")
def get_symbol(file: str) -> Response:
    path = (scryfall.SYMBOL_DIR / file).resolve()
    if path.parent != scryfall.SYMBOL_DIR.resolve() or not path.exists():
        raise HTTPException(404)
    return FileResponse(path, media_type="image/svg+xml", headers=IMMUTABLE)


_image_pool = ThreadPoolExecutor(max_workers=6, thread_name_prefix="img")
_image_pending: set[Path] = set()
_image_lock = threading.Lock()


def _cache_later(url: str, dest: Path) -> None:
    with _image_lock:
        if dest in _image_pending:
            return
        _image_pending.add(dest)

    def job() -> None:
        try:
            scryfall.cache_image(url, dest)
        finally:
            with _image_lock:
                _image_pending.discard(dest)

    _image_pool.submit(job)


@app.get("/api/img/{card_id}")
def get_image(card_id: str, face: int = 0, size: str = "normal") -> Response:
    """Serve from the disk cache; on a miss redirect to Scryfall's CDN and cache it in the background."""
    with dbs() as (cconn, _):
        path, url = scryfall.image_file(cconn, card_id, face, size, download=False)
    if path:
        return FileResponse(path, headers=IMMUTABLE)
    if url:
        dest = scryfall.image_path(card_id, face, size)
        if dest:
            _cache_later(url, dest)
        return RedirectResponse(url, status_code=302)
    raise HTTPException(404, "No image")


# ---------------------------------------------------------------- cards


@app.get("/api/cards/search")
def search_cards(
    q: str = "",
    identity: str | None = Query(None, pattern=r"^[WUBRGwubrg]*$"),
    legal: bool = True,
    online: bool = False,
    order: str = "edhrec",
    page: int = Query(1, ge=1),
    limit: int = Query(60, ge=1, le=175),
) -> dict[str, Any]:
    with dbs() as (cconn, _):
        empty = scryfall.status(cconn)["cards"] < 1000
        if online or empty:
            if not q.strip():
                return {"cards": [], "total": 0, "source": "scryfall"}
            rows, total = scryfall.search_online(cconn, q, identity, legal, order, page)
            source = "scryfall"
        else:
            rows, total = scryfall.search_local(cconn, q, identity, legal, order, limit, (page - 1) * limit)
            source = "local"
        cards = scryfall.serialize_rows(cconn, rows)
    return {"cards": with_lgs(cards), "total": total, "source": source}


@app.get("/api/cards/named")
def card_named(name: str) -> dict[str, Any]:
    with dbs() as (cconn, _):
        row = scryfall.resolve_names(cconn, [name]).get(name.strip())
        if not row:
            raise HTTPException(404, f"Card not found: {name}")
        return with_lgs(scryfall.serialize_rows(cconn, [row]))[0]


@app.get("/api/cards/{card_id}")
def card_by_id(card_id: str) -> dict[str, Any]:
    with dbs() as (cconn, _):
        card = scryfall.cards_by_ids(cconn, [card_id]).get(card_id)
    if not card:
        raise HTTPException(404)
    return with_lgs([card])[0]


@app.get("/api/cards/{oracle_id}/printings")
def card_printings(oracle_id: str) -> list[dict[str, Any]]:
    with dbs() as (cconn, _):
        rows = scryfall.printings(cconn, oracle_id)
        return scryfall.serialize_rows(cconn, rows)


# ---------------------------------------------------------------- decks


class DeckIn(BaseModel):
    name: str = "Untitled deck"
    description: str = ""
    commander_id: str | None = None


class DeckPatch(BaseModel):
    name: str | None = None
    description: str | None = None


class CardIn(BaseModel):
    card_id: str | None = None
    name: str | None = None
    qty: int = Field(1, ge=1, le=250)
    board: Literal["commander", "main", "maybe"] = "main"
    category: str = ""


class EntryPatch(BaseModel):
    qty: int | None = Field(None, ge=0, le=250)
    board: Literal["commander", "main", "maybe"] | None = None
    category: str | None = None
    card_id: str | None = None  # switch printing


class ImportIn(BaseModel):
    name: str = ""
    text: str | None = None
    csv_path: str | None = None
    deck_id: int | None = None  # add to an existing deck instead of creating one


@app.get("/api/decks")
def get_decks() -> list[dict[str, Any]]:
    with dbs() as (cconn, dconn):
        return decks.list_decks(dconn, cconn)


@app.post("/api/decks")
def create_deck(body: DeckIn) -> dict[str, Any]:
    with dbs() as (cconn, dconn):
        deck_id = decks.create_deck(dconn, body.name, body.description)
        if body.commander_id:
            row = cconn.execute("SELECT * FROM cards WHERE id=?", (body.commander_id,)).fetchone()
            if row:
                decks.add_card(dconn, deck_id, row, 1, "commander")
        return deck_or_404(cconn, dconn, deck_id)


@app.get("/api/decks/{deck_id}")
def get_deck(deck_id: int) -> dict[str, Any]:
    with dbs() as (cconn, dconn):
        return deck_or_404(cconn, dconn, deck_id)


@app.patch("/api/decks/{deck_id}")
def patch_deck(deck_id: int, body: DeckPatch) -> dict[str, Any]:
    with dbs() as (cconn, dconn):
        deck_or_404(cconn, dconn, deck_id)
        if body.name is not None:
            dconn.execute("UPDATE decks SET name=? WHERE id=?", (body.name.strip() or "Untitled deck", deck_id))
        if body.description is not None:
            dconn.execute("UPDATE decks SET description=? WHERE id=?", (body.description, deck_id))
        decks.touch(dconn, deck_id)
        dconn.commit()
        return deck_or_404(cconn, dconn, deck_id)


@app.delete("/api/decks/{deck_id}")
def delete_deck(deck_id: int) -> dict[str, bool]:
    with dbs() as (_, dconn):
        dconn.execute("DELETE FROM decks WHERE id=?", (deck_id,))
        dconn.commit()
    return {"deleted": True}


@app.post("/api/decks/{deck_id}/duplicate")
def duplicate_deck(deck_id: int) -> dict[str, Any]:
    with dbs() as (cconn, dconn):
        src = deck_or_404(cconn, dconn, deck_id)
        new_id = decks.create_deck(dconn, f"{src['name']} (copy)", src["description"])
        dconn.execute(
            "INSERT INTO deck_cards(deck_id, card_id, oracle_id, name, qty, board, category, added_at) "
            "SELECT ?, card_id, oracle_id, name, qty, board, category, added_at FROM deck_cards WHERE deck_id=?",
            (new_id, deck_id),
        )
        dconn.commit()
        return deck_or_404(cconn, dconn, new_id)


@app.post("/api/decks/{deck_id}/cards")
def add_card(deck_id: int, body: CardIn) -> dict[str, Any]:
    with dbs() as (cconn, dconn):
        deck_or_404(cconn, dconn, deck_id)
        row = None
        if body.card_id:
            row = cconn.execute("SELECT * FROM cards WHERE id=?", (body.card_id,)).fetchone()
        elif body.name:
            row = scryfall.resolve_names(cconn, [body.name]).get(body.name.strip())
        if row is None:
            raise HTTPException(404, "Card not found")
        decks.add_card(dconn, deck_id, row, body.qty, body.board, body.category)
        return deck_or_404(cconn, dconn, deck_id)


@app.patch("/api/decks/{deck_id}/cards/{entry_id}")
def patch_entry(deck_id: int, entry_id: int, body: EntryPatch) -> dict[str, Any]:
    with dbs() as (cconn, dconn):
        entry = dconn.execute("SELECT * FROM deck_cards WHERE id=? AND deck_id=?", (entry_id, deck_id)).fetchone()
        if not entry:
            raise HTTPException(404, "Entry not found")
        if body.qty == 0:
            dconn.execute("DELETE FROM deck_cards WHERE id=?", (entry_id,))
        else:
            if body.qty is not None:
                dconn.execute("UPDATE deck_cards SET qty=? WHERE id=?", (body.qty, entry_id))
            if body.category is not None:
                dconn.execute("UPDATE deck_cards SET category=? WHERE id=?", (body.category.strip(), entry_id))
            if body.card_id:
                row = cconn.execute("SELECT id, oracle_id, name FROM cards WHERE id=?", (body.card_id,)).fetchone()
                if not row or row["oracle_id"] != entry["oracle_id"]:
                    raise HTTPException(400, "Printing does not belong to this card")
                dconn.execute("UPDATE deck_cards SET card_id=? WHERE id=?", (row["id"], entry_id))
            if body.board is not None and body.board != entry["board"]:
                other = dconn.execute(
                    "SELECT id, qty FROM deck_cards WHERE deck_id=? AND oracle_id=? AND board=? AND id<>?",
                    (deck_id, entry["oracle_id"], body.board, entry_id),
                ).fetchone()
                if other:  # merge into the entry already on that board
                    qty = (body.qty or entry["qty"]) + other["qty"]
                    dconn.execute("UPDATE deck_cards SET qty=? WHERE id=?", (qty, other["id"]))
                    dconn.execute("DELETE FROM deck_cards WHERE id=?", (entry_id,))
                else:
                    dconn.execute("UPDATE deck_cards SET board=? WHERE id=?", (body.board, entry_id))
        decks.touch(dconn, deck_id)
        dconn.commit()
        return deck_or_404(cconn, dconn, deck_id)


@app.delete("/api/decks/{deck_id}/cards/{entry_id}")
def delete_entry(deck_id: int, entry_id: int) -> dict[str, Any]:
    with dbs() as (cconn, dconn):
        dconn.execute("DELETE FROM deck_cards WHERE id=? AND deck_id=?", (entry_id, deck_id))
        decks.touch(dconn, deck_id)
        dconn.commit()
        return deck_or_404(cconn, dconn, deck_id)


@app.post("/api/decks/{deck_id}/categories/rename")
def rename_category(deck_id: int, old: str, new: str) -> dict[str, Any]:
    with dbs() as (cconn, dconn):
        dconn.execute("UPDATE deck_cards SET category=? WHERE deck_id=? AND category=?", (new.strip(), deck_id, old))
        decks.touch(dconn, deck_id)
        dconn.commit()
        return deck_or_404(cconn, dconn, deck_id)


@app.get("/api/decks/{deck_id}/export")
def export_deck(deck_id: int, categories: bool = True) -> PlainTextResponse:
    with dbs() as (cconn, dconn):
        deck = deck_or_404(cconn, dconn, deck_id)
    return PlainTextResponse(decks.export_text(deck, categories))


@app.get("/api/decks/{deck_id}/bookmarks", response_model=None)
def deck_bookmarks(
    deck_id: int,
    format: Literal["html", "json", "summary"] = "html",
    maybe: bool = False,
    scryfall_links: bool = True,
    folder: str | None = None,
) -> Response | dict[str, Any]:
    """Vivaldi bookmarks for the deck's shopping list: `html` (File > Import > Bookmarks HTML file),
    `json` (a whole Chromium/Vivaldi profile `Bookmarks` file) or `summary` (folders and totals)."""
    with dbs() as (cconn, dconn):
        deck = deck_or_404(cconn, dconn, deck_id)
    groups, total = workspace.deck_bookmark_groups(deck, include_maybe=maybe, scryfall_fallback=scryfall_links)
    name = (folder or "").strip() or f"{deck['name']} - {workspace.brl(total)}"
    if format == "summary":
        return {
            "folder": name,
            "total": round(total, 2),
            "folders": [
                {"name": key, "links": len(rows), "total": round(sum(r.get("best_price") or 0 for r in rows), 2)}
                for key, rows in groups.items()
            ],
        }
    slug = re.sub(r"[^A-Za-z0-9]+", "-", deck["name"]).strip("-").lower() or "deck"
    if format == "json":
        body = json.dumps(bookmarks.build_chromium_json(name, groups, "url"), ensure_ascii=False, indent=3)
        media = "application/json"
    else:
        body = bookmarks.build_netscape_html(name, groups, "url")
        media = "text/html"
    return Response(
        body,
        media_type=f"{media}; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{slug}.bookmarks.{format}"'},
    )


@app.get("/api/workspace/csvs")
def workspace_csvs() -> list[dict[str, Any]]:
    return workspace.list_csvs()


@app.post("/api/import")
def import_deck(body: ImportIn) -> dict[str, Any]:
    if body.csv_path:
        try:
            items = workspace.csv_items(body.csv_path)
        except FileNotFoundError:
            raise HTTPException(404, f"CSV not found: {body.csv_path}")
        default_name = Path(body.csv_path).stem
    elif body.text:
        items = decks.parse_decklist(body.text)
        default_name = "Imported deck"
    else:
        raise HTTPException(400, "Give text or csv_path")
    if not items:
        raise HTTPException(400, "No cards found in the list")
    with dbs() as (cconn, dconn):
        if body.deck_id:
            deck_or_404(cconn, dconn, body.deck_id)
            deck_id = body.deck_id
        else:
            deck_id = decks.create_deck(dconn, body.name or default_name)
        missing = decks.import_items(dconn, cconn, deck_id, items)
        dconn.commit()
        return {"deck": deck_or_404(cconn, dconn, deck_id), "missing": missing}


# ---------------------------------------------------------------- built frontend (optional)

DIST = Path(__file__).resolve().parents[1] / "frontend" / "dist"
if DIST.exists():
    app.mount("/", StaticFiles(directory=DIST, html=True), name="frontend")
