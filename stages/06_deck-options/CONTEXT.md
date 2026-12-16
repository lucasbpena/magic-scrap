# 06_deck-options - playable deck options per budget

One job: from the priced card pool, build complete Commander decks (commander + 99) for a few budgets, each with a real deck structure, and save them as decks in the deckbuilder.

## Inputs
- Working (this run): `../04_csv-prices/output/edh-sidar-prices.csv` (EDHREC pool with inclusion, synergy and cheapest in-stock R$ price; any commander's Stage 04 output works)
- Working (this run): `../04_csv-prices/output/precon-sidar-prices.csv` (extra candidates and prices; optional)
- Reference (every run): `../../_shared/scryfall.py` (type line, mana value, produced mana, role tags, game changers)
- Reference (every run): `../../app/CONTEXT.md` (where the decks land)

## Process
1. If the priced CSV is missing, stop and say so (run Stage 04 first). If `data/scryfall.sqlite` is empty, run `uv run _shared/scryfall.py sync`.
2. From the workspace root:
   ```
   uv run --group analysis --group app stages/06_deck-options/deck_options.py \
     --prices stages/04_csv-prices/output/edh-sidar-prices.csv \
     --extra stages/04_csv-prices/output/precon-sidar-prices.csv \
     --commander "Sidar Jabari of Zhalfir" --tribe Knight --sources W=20 U=12 B=18 \
     --budgets 200 400 800 --to-app
   ```
   For another commander: fetch its EDHREC CSV (`_shared/edhrec.py`), price it in Stage 04, then change `--prices`, `--commander`, `--tribe` (or drop it) and `--sources`.

Each budget is an exact MILP: maximize the sum of `inclusion + 0.3 x synergy` over the 99, with 37 lands (`--lands`), land sources per color (`--sources`; fetch lands count for the types they fetch), at most 3 colorless utility lands, at least 10 ramp / 8 draw / 8 removal / 2 wipes / 3 protection (Scryfall Tagger roles), a tribal core (`--tribe-min`, default 26), average mana value <= 3.3, at most four 6+ drops, at least 16 plays at 0-2, at most `--max-gc` game changers (default 3), and accumulated price <= budget (basics R$1). Cards out of stock at every shop are skipped. A "No budget" option is always added. A "Best value" option is added too: the structured deck with the highest score per real (Dinkelbach iterations of the same MILP).

## Outputs
- `<commander-slug>-r<budget>.txt` and `<commander-slug>-max.txt` -> `output/`: import-ready decklists with `// Category` headers
- `options.md` -> `output/`: comparison table (cost, score, curve, tribe count, roles, sources), the most expensive buys per option, what each step up adds, and the cards no shop has in stock
- With `--to-app`: one deck per option in `data/decks.sqlite` named `<Commander> - R$ <budget>` (re-running replaces them)

## Check
Open each option in the deckbuilder: 100/100 cards, “Commander legal”, no red checks. Write `output/check.md` with first line `pass` (or `fail: <why>`).
