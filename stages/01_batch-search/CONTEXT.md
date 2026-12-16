# 01_batch-search - search UG CardShop and Vault of Cards

One job: scrape UG CardShop and Vault of Cards for every Scryfall card link in the source Obsidian note.

## Inputs
- Reference (every run): `../../_shared/scraper.py`
- Reference (every run): `../../_shared/card_names_pt.json`
- Reference (every run): `../../_shared/stores-and-schemas.md`
- External source: `/home/lucas/GoogleDrive/Obsidian/_Archive/Daily/26-06-07.md`

Do NOT load: `stages/02_daytrade-fallback/`, `stages/03_publish-note/`, or raw JSON outputs into context.

## Process
1. Confirm `/home/lucas/GoogleDrive/Obsidian/_Archive/Daily/26-06-07.md` and `../../_shared/card_names_pt.json` exist; if missing, stop and report.
2. Run `uv run stages/01_batch-search/batch_search.py` from the workspace root (resumes safely; skips cards whose prior status is not `error` or `blocked`).
3. Ensure `daytrade_results.json` is present in `output/` alongside `market_search_results.json` before moving to Stage 02.

## Outputs
- `market_search_results.json` -> `output/`
- `daytrade_results.json` -> `output/` (English DayTradeMagic baseline)

## Check
Run a quick Python check confirming `output/market_search_results.json` and `output/daytrade_results.json` are valid non-empty JSON and report any entries with status `error` or `blocked`. Write `output/check.md` with first line `pass` (or `fail: <why>`).
