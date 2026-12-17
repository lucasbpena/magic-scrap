# Stores, Schemas, and Shared Scraper

Reference rules for `_shared/scraper.py` and the pipeline JSON artifacts.

## Stores

Defined in `STORES` inside `_shared/scraper.py`:
- `daytrade`: DayTradeMagic (`https://www.daytrademagic.com.br/?view=ecom/home`) — uses `#fSearch` form submission; exact matches often redirect straight to the item page.
- `ugcardshop`: UG CardShop (`https://www.ugcardshop.com.br/...`) — direct search URL template.
- `vault`: Vault of Cards (`https://www.vaultofcards.com.br/...`) — direct search URL template.

Every search goes through `scrape_stores()`: one thread and one browser per shop, so a slow or blocked shop never holds up the others. Each shop's `delay` in `STORES` is its rate limit, the seconds between two searches (DayTradeMagic 6, UG CardShop 2, Vault of Cards 2). To add a shop, add it to `STORES`.

## Portuguese fallback

On every shop, a card not found by its English name is searched by its Portuguese name. `_shared/pt_names.py` supplies it: `card_names_pt.json` first (hand-kept), then Scryfall's Portuguese printings. A saved `not_found` is searched again if the last query tried is not the card's final fallback.

## Ad-hoc single-card CLI

Run from the workspace root:
`uv run _shared/scraper.py "Card Name" --headless --json` (the Portuguese name is looked up; `--alternate-name "Nome PT"` overrides it)

## External Obsidian paths

- **Source deck note** (read-only): `/home/lucas/GoogleDrive/Obsidian/_Archive/Daily/26-06-07.md` (section `#magic Baralho knights`, Scryfall URLs)
- **Destination comparison note** (updated in place): `/home/lucas/GoogleDrive/Obsidian/0 Journal/Media/Baralhos Knights.md` (under `# Baralhos Knights`)

## Artifact shapes

- `market_search_results.json`: dict keyed by Scryfall URL -> `{query, source, stores: {daytrade, ugcardshop, vault}}`, each store holding a `search_store` result `{store, status, query, url, printings, error}`.
- `card_names_pt.json`: list of `{query, english, portuguese, source}`; `portuguese` may be empty.

## Vivaldi bookmarks (`_shared/bookmarks.py`)

Turns any CSV with a link column (default `best_url`) into a bookmark folder, one subfolder per `best_store`:
`uv run _shared/bookmarks.py stages/05_synergy-analysis/output/deck_budget_200_to_buy.csv --folder "Sidar R$200"`

The deckbuilder exports any deck the same way (deck page > “Vivaldi bookmarks”).

Writes `<stem>.bookmarks.json` (Chromium/Vivaldi profile `Bookmarks` format, Vivaldi's 4 roots, valid checksum; to use it, close Vivaldi, back up `~/.config/vivaldi/Default/Bookmarks` and replace it) and `<stem>.bookmarks.html` (Vivaldi menu > File > Import from Applications or Files > Bookmarks HTML file). Titles: `NN. Name — R$ price (acc. R$ total) · Store`.

## EDHREC scraper (`_shared/edhrec.py`)

Fetches recommended cards (from `https://json.edhrec.com/pages/{page_path}.json`) or precon decklists (from `https://edhrec.com/precons/{slug}`), and enriches CSV exports with Scryfall URLs and Portuguese names (`card_names_pt.json` + the Scryfall card DB below; every card it looks up is stored there in full).

Run from the workspace root:
`uv run _shared/edhrec.py "Sidar Jabari of Zhalfir" --section "Top Cards" --out top_cards.csv`
`uv run _shared/edhrec.py --precon "https://edhrec.com/precons/cavalry-charge" --out precon.csv`

Options:
- `--precon TARGET`: fetch a precon decklist from a precon URL (e.g. `https://edhrec.com/precons/cavalry-charge`), path, or name.
- `--type {auto,commander,card,precon}`: defaults to `auto` (tries `commanders/<slug>`, falls back to `cards/<slug>` on 404/403). Also accepts `top` / `top-cards` / `top/week` / `top/month` / `top/year`, `precons/<slug>`, or a full EDHREC URL.
- `--section NAME`: filter to specific section header(s) (e.g. `--section "Top Cards"`).
- `--enrich`: populate `scryfall_url` and `name_pt` in JSON output (always enabled for CSV).
- `--csv`: print CSV to stdout.
- `--out PATH`: write JSON or CSV output to a file (`.csv` extension writes CSV).

CSV columns: `name, name_pt, count, slug, url, scryfall_url, num_decks, potential_decks, inclusion, synergy, lift, sections`.

## Scryfall card DB (`_shared/scryfall.py`)

Every Scryfall lookup in the workspace goes through this module. Cards are stored in `data/scryfall.sqlite` (gitignored) with oracle text, mana cost and type line in Scryfall notation (`{2}{W}{U}`, `{T}`), faces (DFC/split/adventure), power/toughness/loyalty, color identity, produced mana, keywords, legalities, game-changer flag, EDHREC rank, USD/EUR prices and image URLs. Images and mana-symbol SVGs are cached under `data/images/` and `data/symbols/`.

Run from the workspace root:
`uv run _shared/scryfall.py sync` (Oracle Cards bulk file, ~35k cards, symbols, and deck-role tags from Scryfall Tagger; ~45 MB, under a minute)
`uv run _shared/scryfall.py card "Sol Ring"` (print one card; `--json` for the stored fields)
`uv run _shared/scryfall.py csv edh-sidar.csv --images` (make sure every card of a CSV is cached, and download its images)
`uv run _shared/scryfall.py status`

- Names resolve case- and accent-insensitively, by full name or front face; misses are fetched from `/cards/collection` (75 per request, <= 10 requests/s) and stored, so the DB also fills up without a sync.
- Deck roles (`card_roles` table): ramp, draw, removal, wipe, tutor, counter, protection, recursion, derived from Tagger oracle tags (each tag with its descendants). Without a sync, oracle-text patterns stand in.
- Python use: `scryfall.connect()`, `resolve_names(conn, names)`, `serialize_rows(conn, rows)`, `image_file(conn, card_id, face, size)`, `search_local(conn, "t:creature role:ramp mv<=2")`.

