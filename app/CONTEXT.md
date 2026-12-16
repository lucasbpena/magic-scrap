# app - Commander deckbuilder

One job: build and study Commander decks in the browser, on top of the local Scryfall card database and the LGS prices the pipeline scrapes.

## Run it
From anywhere: `app/start.sh` (then open http://127.0.0.1:5173). It syncs the card DB on first run, installs the frontend packages if needed, and starts both servers. Ctrl+C stops both.
- `app/start.sh --sync` refreshes the card DB first (Scryfall updates the bulk file daily; weekly is plenty).
- `BACKEND_PORT` (default 8765) and `FRONTEND_PORT` (default 5173) change the ports.

## Inputs
- Reference (every run): `../_shared/scryfall.py` (card DB, images, symbols, role tags)
- Reference (every run): `../_shared/stores-and-schemas.md`
- Working (this run): `../stages/04_csv-prices/output/` (`*-prices.csv` give each card's cheapest in-stock R$ price; newest file wins)

## How it is built
| Piece | Where | Job |
|---|---|---|
| Card DB | `../data/scryfall.sqlite` | One row per printing; Scryfall text and `{W}{U}` notation kept verbatim. Safe to delete: decks re-resolve by name. |
| Decks DB | `../data/decks.sqlite` | `decks` + `deck_cards` (card id, name, qty, board `commander`/`main`/`maybe`, category; empty category = by card type). |
| Images | `../data/images/<size>/` | First view redirects to Scryfall's CDN and caches the file in the background; later views are served from disk. |
| Backend | `backend/server.py` (FastAPI) | `/api/cards/search`, `/api/cards/{oracle_id}/printings`, `/api/img/{id}`, `/api/symbols`, `/api/decks/...` (incl. `/bookmarks`), `/api/import`, `/api/status`, `/api/sync` |
| Import/export | `backend/decks.py` | Parses MTGO / Arena / Archidekt / Moxfield lists (`1x Name (SET) 123 [Category]`, `// Section` or bare `Commander` / `Deck` / `Sideboard` headers, `*CMDR*`). |
| Pipeline bridge | `backend/workspace.py` | LGS prices from Stage 04; any workspace CSV with a `name` column can be imported as a deck. |
| Frontend | `frontend/` (Vite + React + TS) | Deck list, deck editor, card DB page. |

## The deck editor
- Views: Stacks (overlapping cards per category, masonry), Grid, List (table with qty steppers and prices) and Text (export). Group by category, type, mana value, color or role; sort by mana value, name, price or type.
- Drag cards between columns to change category or board (Commander / Maybeboard), drag search results into any column, or drop on the dashed box to start a new category. Hover any card for a large preview (both faces for DFCs); click for oracle text, legality, prices, printings and the category picker.
- Search panel: local, instant, limited to the commander's color identity and Commander-legal cards by default. Syntax: words (name), `t:` `o:` `mv` `pow` `tou` `c:` `id:` `r:` `s:` `kw:` `role:` `is:commander` `is:gc` `usd`, with `-` negation and `= < > <= >=`. The “Scryfall” box sends full Scryfall syntax online and caches the results.
- Stats: card count, lands vs. Karsten's suggested count, mana curve (creatures vs. other), color balance (mana symbols vs. lands that make each color), card types, deck roles against a 10 ramp / 10 draw / 8 removal / 2 wipes template, opening-hand land odds (hypergeometric), commander-on-curve odds, Scryfall USD and LGS R$ totals, most expensive cards. Clicking a column or row highlights those cards in the deck.
- Commander checks: commander present and eligible, partner/background pairs, exactly 100 cards, singleton, color identity, banned / not legal, game changers (bracket hint).
- Sample hand: draw 7 from the 99, mulligan, draw more.
- Vivaldi bookmarks: the deck's shopping list (cheapest in-stock LGS listing per card, one folder per store, ranked by price with the running total; basics left out; optionally the maybeboard and Scryfall links for cards no shop has) as an importable `.html` or a profile `Bookmarks` `.json`, built with `_shared/bookmarks.py` (`/api/decks/{id}/bookmarks?format=html|json|summary`).

## Check
`cd app/frontend && npm run build` passes (typecheck + bundle), and `curl -s 127.0.0.1:8765/api/status` reports `cards` > 30000 after a sync.
