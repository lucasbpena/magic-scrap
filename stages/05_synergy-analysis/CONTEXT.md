# 05_synergy-analysis - synergy vs. price, best deck per budget, mana check

One job: rank the priced EDHREC pool by cost-advantage (synergy per real, Pareto frontier) and, for a set of accumulated-price cuts, find the `N_CARDS` (default 100) cards that maximize total synergy within each budget.

## Inputs
- Working (this run): `../04_csv-prices/output/edh-sidar-prices.csv` (set `PRICES_CSV` in the notebook's first code cell for another commander)
- Working (this run): `../04_csv-prices/output/precon-sidar-prices.csv` (precon list + Scryfall fields; `uv run stages/04_csv-prices/csv_prices.py precon-sidar.csv --build-only`)
- Reference (every run): `../../_shared/bookmarks.py`

## Process
1. If the priced CSV is missing, stop and say so (run Stage 04 first).
2. Open `synergy_cost.ipynb` and edit the parameters cell if needed (`N_CARDS`, `BUDGET_CUTS`), or run it headless from this folder:
   `uv run --group analysis jupyter nbconvert --to notebook --execute --inplace synergy_cost.ipynb`

The budget optimum is an exact MILP (`scipy.optimize.milp`): exactly `N_CARDS` cards, accumulated price <= budget, max total synergy.
Budgets in `PRECON_BUDGETS` (default R$200) are built on the precon's non-creature cards. Default `PRECON_OWNED = False`: precon basics are fixed and the other precon non-creatures compete for slots and budget with a `PRECON_BONUS` (keep as many as the budget allows, drop the expensive ones); the commander is outside the budget. `PRECON_OWNED = True`: all precon non-creatures are kept at R$0 and the budget buys the open slots.
3. Then run `mana_check.ipynb` (same command) for the `BUDGET` deck (default R$200): color identity, mana curve, pips vs. sources, basics fill / rebalance, final shopping list.

## Outputs
- Executed `synergy_cost.ipynb` (tables + charts inline)
- `synergy_vs_price.png`, `synergy_vs_budget.png`, `picks_per_budget.png` -> `output/`
- `deck_budget_<R$>.csv` -> `output/`, one deck list per budget cut
- `deck_budget_<R$>.csv` for each focus budget (with `source, copies, paid, accumulated_price`, links, mana fields), plus `deck_budget_<R$>_to_buy.csv` and its `.bookmarks.json` / `.bookmarks.html` (Vivaldi)
- Executed `mana_check.ipynb`; `mana_curve_<R$>.png`, `mana_colors_<R$>.png`, `deck_budget_<R$>_final.csv`, `deck_budget_<R$>_final_to_buy.csv` (+ bookmarks) -> `output/`

## Check
A person reads the notebook: the deck at each cut has `N_CARDS` cards, stays within budget, and the type-mix table has a playable land count. Write `output/check.md` with first line `pass` (or `fail: <why>`).
