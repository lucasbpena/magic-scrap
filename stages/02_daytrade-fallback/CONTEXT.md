# 02_daytrade-fallback - retry missed DayTradeMagic cards

One job: search DayTradeMagic using Portuguese card names for cards that had no editions in the English DayTradeMagic results.

## Inputs
- Working (this run): `../01_batch-search/output/daytrade_results.json`
- Reference (every run): `../../_shared/scraper.py`
- Reference (every run): `../../_shared/card_names_pt.json`
- Reference (every run): `../../_shared/stores-and-schemas.md`

Do NOT load: `../01_batch-search/output/market_search_results.json`, `stages/03_publish-note/`, or full JSON payloads into context.

## Process
1. If `../01_batch-search/output/daytrade_results.json` or `../../_shared/card_names_pt.json` is missing, stop and say which.
2. Run `uv run stages/02_daytrade-fallback/daytrade_fallback.py` from the workspace root (resumes safely; skips cards whose prior status is not `blocked` or `error`).

## Outputs
- `daytrade_fallback_results.json` -> `output/`

## Check
Confirm `output/daytrade_fallback_results.json` is valid JSON and no cards remain in `blocked` or `error` status (or note remaining blocks). Write `output/check.md` with first line `pass` (or `fail: <why>`).
