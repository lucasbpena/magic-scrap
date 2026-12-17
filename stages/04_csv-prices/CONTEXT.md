# 04_csv-prices - price an EDHREC CSV on every shop

One job: search every card of an EDHREC CSV export (e.g. `edh-sidar.csv`, made by `_shared/edhrec.py`) on DayTradeMagic, UG CardShop and Vault of Cards, and write the CSV back with prices, stock and links.

## Inputs
- Working (this run): an EDHREC CSV at the workspace root, e.g. `edh-sidar.csv` (columns from `_shared/edhrec.py`; `name_pt` is the fallback query on every shop; blanks are looked up by `_shared/pt_names.py`)
- Reference (every run): `../../_shared/scraper.py`
- Reference (every run): `../../_shared/scryfall.py` (card fields; run `uv run _shared/scryfall.py sync` once so lookups are local)
- Reference (every run): `../../_shared/stores-and-schemas.md`

Do NOT load: the per-shop JSON caches in `output/` into context (they hold every printing).

## Process
1. If the input CSV is missing, stop and say so.
2. Scrape the three shops and merge. One command runs them in parallel, one thread and browser per shop, each with its own rate limit. From the workspace root:
   ```
   uv run stages/04_csv-prices/csv_prices.py edh-sidar.csv
   ```
   Each shop checkpoints after every card; rerunning resumes and retries only `error` / `blocked` cards (Cloudflare challenges) and cards not found before their Portuguese name was tried. `--stores` picks shops, `--delay N` overrides every rate limit, `--build-only` only merges, `--limit N` is for quick tests.
3. Rerun step 2 until no card is `blocked` or `error` (or accept the remainder).

## Outputs
- `<csv-stem>-prices.csv` -> `output/`: the input columns plus Scryfall `type_line, cmc, mana_cost, color_identity, produced_mana, oracle_text, power, toughness, rarity, scryfall_id, image_url` (Scryfall notation kept, e.g. `{1}{W}{U}{B}`, `{T}: Add {C}{C}.`), `best_price, best_store, best_url` (cheapest in-stock listing across shops, R$ as a float) and per shop `<store>_status, <store>_price, <store>_stock, <store>_url`.
- `<csv-stem>.<store>.json` -> `output/`: raw `search_store` results per shop (resume cache).
- Card fields come from `data/scryfall.sqlite`; the older `<csv-stem>.scryfall.json` caches in `output/` are no longer read or written.

## Check
Count rows per `<store>_status` in the priced CSV; report cards still `blocked`/`error` and how many have a `best_price`. Write `output/check.md` with first line `pass` (or `fail: <why>`).
