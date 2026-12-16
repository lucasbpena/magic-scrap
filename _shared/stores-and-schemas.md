# Stores, Schemas, and Shared Scraper

Reference rules for `_shared/scraper.py` and the pipeline JSON artifacts.

## Stores

Defined in `STORES` inside `_shared/scraper.py`:
- `daytrade`: DayTradeMagic (`https://www.daytrademagic.com.br/?view=ecom/home`) — uses `#fSearch` form submission; exact matches often redirect straight to the item page.
- `ugcardshop`: UG CardShop (`https://www.ugcardshop.com.br/...`) — direct search URL template.
- `vault`: Vault of Cards (`https://www.vaultofcards.com.br/...`) — direct search URL template.

## Ad-hoc single-card CLI

Run from the workspace root:
`uv run _shared/scraper.py "Card Name" --alternate-name "Nome PT" --headless --json`

## External Obsidian paths

- **Source deck note** (read-only): `/home/lucas/GoogleDrive/Obsidian/_Archive/Daily/26-06-07.md` (section `#magic Baralho knights`, Scryfall URLs)
- **Destination comparison note** (updated in place): `/home/lucas/GoogleDrive/Obsidian/0 Journal/Media/Baralhos Knights.md` (under `# Baralhos Knights`)

## Artifact shapes

- `market_search_results.json`: dict keyed by Scryfall URL -> `{query, source, stores: {ugcardshop, vault}}`.
- `daytrade_results.json`: list of `{query, source, product, url, editions: [{edition, stock, price, language, quality, extras}]}`.
- `daytrade_fallback_results.json`: dict keyed by Scryfall URL -> `search_store` result plus `{source, english, portuguese}`.
- `card_names_pt.json`: list of `{source, english, portuguese}` (or `{query, portuguese}` for `batch_search.py`).

## Vivaldi bookmarks (`_shared/bookmarks.py`)

Turns any CSV with a link column (default `best_url`) into a bookmark folder, one subfolder per `best_store`:
`uv run _shared/bookmarks.py stages/05_synergy-analysis/output/deck_budget_200_to_buy.csv --folder "Sidar R$200"`

Writes `<stem>.bookmarks.json` (Chromium/Vivaldi profile `Bookmarks` format, Vivaldi's 4 roots, valid checksum; to use it, close Vivaldi, back up `~/.config/vivaldi/Default/Bookmarks` and replace it) and `<stem>.bookmarks.html` (Vivaldi menu > File > Import from Applications or Files > Bookmarks HTML file). Titles: `NN. Name — R$ price (acc. R$ total) · Store`.

## EDHREC scraper (`_shared/edhrec.py`)

Fetches recommended cards (from `https://json.edhrec.com/pages/{page_path}.json`) or precon decklists (from `https://edhrec.com/precons/{slug}`), and enriches CSV exports with Scryfall URLs and Portuguese names (`card_names_pt.json` + Scryfall API).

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
