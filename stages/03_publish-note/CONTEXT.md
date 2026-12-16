# 03_publish-note - build comparison tables in Obsidian

One job: merge the three shop result files and update the `# Baralhos Knights` section in the target Obsidian note.

## Inputs
- Working (this run): `../01_batch-search/output/daytrade_results.json`
- Working (this run): `../01_batch-search/output/market_search_results.json`
- Working (this run): `../02_daytrade-fallback/output/daytrade_fallback_results.json`
- Reference (every run): `../../_shared/stores-and-schemas.md`
- External source: `/home/lucas/GoogleDrive/Obsidian/_Archive/Daily/26-06-07.md`

Do NOT load: `_shared/scraper.py`, `_shared/card_names_pt.json`, or raw JSON files into context.

## Process
1. If any of the three working JSON inputs or `/home/lucas/GoogleDrive/Obsidian/0 Journal/Media/Baralhos Knights.md` is missing, stop and say which.
2. Run `uv run stages/03_publish-note/update_note.py` from the workspace root.

## Outputs
- Updated `# Baralhos Knights` section in `/home/lucas/GoogleDrive/Obsidian/0 Journal/Media/Baralhos Knights.md`

## Check
A person opens `/home/lucas/GoogleDrive/Obsidian/0 Journal/Media/Baralhos Knights.md` in Obsidian and confirms the Deck cost, Lowest-price mix, and Card availability tables rendered cleanly. Write `output/check.md` with first line `pass` (or `fail: <why>`).
