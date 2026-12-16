# magic-scrap

Scrape Magic: The Gathering card prices and stock across Brazilian LGS shops and publish a comparison table to Obsidian.

> Invariant note: Only `AGENTS.md` is kept at the root (no `CLAUDE.md` or `GEMINI.md` pointer files), per owner preference.

## Where things live

| Folder | What it holds |
|---|---|
| `stages/` | the scraping and publishing pipeline, in execution order |
| `_shared/` | factory: LGS scraper (`scraper.py`), EDHREC scraper (`edhrec.py`), Scryfall card DB (`scryfall.py`), Vivaldi bookmarks (`bookmarks.py`), PT-BR lookup (`card_names_pt.json`), store/schema rules |
| `app/` | Commander deckbuilder: FastAPI backend + React frontend, started by `app/start.sh` |
| `data/` | gitignored, rebuildable: `scryfall.sqlite` (cards), `decks.sqlite` (your decks - back it up), `images/`, `symbols/` |
| `_tools/` | workspace utilities; `links.py` checks every link and contract input path |

## Route by what just happened

| If | Go to | Then stop at |
|---|---|---|
| reading the pipeline overview | [CONTEXT.md](CONTEXT.md) | — |
| starting a batch search run | [01_batch-search](stages/01_batch-search/CONTEXT.md) | the stage's check |
| `01_batch-search` passed its check | [02_daytrade-fallback](stages/02_daytrade-fallback/CONTEXT.md) | the stage's check |
| `02_daytrade-fallback` passed its check | [03_publish-note](stages/03_publish-note/CONTEXT.md) | the stage's check |
| pricing an EDHREC CSV (e.g. `edh-sidar.csv`) on all shops | [04_csv-prices](stages/04_csv-prices/CONTEXT.md) | the stage's check |
| `04_csv-prices` passed its check | [05_synergy-analysis](stages/05_synergy-analysis/CONTEXT.md) | the stage's check |
| `05_synergy-analysis` passed its check, or asked for deck options for a commander | [06_deck-options](stages/06_deck-options/CONTEXT.md) | the stage's check |
| making Vivaldi bookmarks from a deck CSV | [stores-and-schemas](_shared/stores-and-schemas.md) | `.bookmarks.json` / `.html` written |
| searching one card ad-hoc | [stores-and-schemas](_shared/stores-and-schemas.md) | CLI output |
| fetching EDHREC card recommendations | [stores-and-schemas](_shared/stores-and-schemas.md) | CLI / JSON output |
| looking up card text, mana cost or images (Scryfall) | [stores-and-schemas](_shared/stores-and-schemas.md) | CLI output |
| building or studying a Commander deck in the browser | [app](app/CONTEXT.md) | the app's check |
| asked for status | scan `stages/*/output/` and any `check.md` | report what exists |

## The one rule

Nothing moves to the next stage until the last one's check passes.
