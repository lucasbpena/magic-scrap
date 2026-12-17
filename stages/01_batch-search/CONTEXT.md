# 01_batch-search - search every shop

One job: search DayTradeMagic, UG CardShop and Vault of Cards for every Scryfall card link in the source Obsidian note, in English and then in Portuguese.

## Inputs
- Reference (every run): `../../_shared/scraper.py`
- Reference (every run): `../../_shared/pt_names.py`
- Reference (every run): `../../_shared/card_names_pt.json`
- Reference (every run): `../../_shared/stores-and-schemas.md`
- External source: `/home/lucas/GoogleDrive/Obsidian/_Archive/Daily/26-06-07.md`

Do NOT load: `stages/03_publish-note/` or raw JSON outputs into context.

## Process
1. Confirm `/home/lucas/GoogleDrive/Obsidian/_Archive/Daily/26-06-07.md` exists; if missing, stop and report.
2. Run `uv run stages/01_batch-search/batch_search.py` from the workspace root. The shops run in parallel, one thread each with its own rate limit. It resumes safely: only cards that are missing, `error`, `blocked`, or not found before their Portuguese name was tried are searched.
3. Rerun step 2 until no card is `blocked` or `error` (or accept the remainder).

## Outputs
- `market_search_results.json` -> `output/` (all three shops)

## Check
Run a quick Python check confirming `output/market_search_results.json` is valid non-empty JSON with all three shops for every card, and report any entries with status `error` or `blocked`. Write `output/check.md` with first line `pass` (or `fail: <why>`).
