# magic-scrap - the pipeline

The flow in one line: extract deck card links, scrape shop stock and prices, fallback to Portuguese names on DayTradeMagic, and publish the Obsidian comparison note.

| Stage | Job |
|---|---|
| `01_batch-search` | Search UG CardShop and Vault of Cards |
| `02_daytrade-fallback` | Retry missed DayTradeMagic cards in Portuguese |
| `03_publish-note` | Build comparison tables in Obsidian |

A second track starts from an EDHREC CSV instead of the deck note:

| Stage | Job |
|---|---|
| `04_csv-prices` | Price every card of an EDHREC CSV on all three shops |
| `05_synergy-analysis` | Notebooks: synergy vs. price, best deck per budget cut (R$200 built on the precon), mana curve/colors check |
| `06_deck-options` | Complete, playable deck options per budget (lands, colors, roles, tribe, curve), saved into the deckbuilder |

Each stage's own `CONTEXT.md` holds its inputs, outputs, and check.

Beside the pipeline, [app/](app/CONTEXT.md) is a Commander deckbuilder (`app/start.sh`) that reads the same Scryfall card DB and shows Stage 04's LGS prices next to each card.

Factory (stable, every run): `_shared/scraper.py`, `_shared/scryfall.py`, `_shared/card_names_pt.json`, `_shared/stores-and-schemas.md`
Product (new each run): each stage's `output/` (and the updated Obsidian note in Stage 03)

Status is whatever exists: a stage is complete when its `output/` holds an artifact and any `check.md` there says `pass`.
