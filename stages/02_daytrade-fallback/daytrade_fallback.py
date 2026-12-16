"""Restore Portuguese-name DayTrade searches for cards missed in English.

Run from the workspace root with:
    uv run stages/02_daytrade-fallback/daytrade_fallback.py
"""

import json
import sys
import time
from pathlib import Path

from camoufox.sync_api import Camoufox

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from _shared.scraper import search_store


STAGE_DIR = Path(__file__).resolve().parent
PT_NAMES = json.loads((ROOT / "_shared/card_names_pt.json").read_text(encoding="utf-8"))
EN_RESULTS = json.loads((ROOT / "stages/01_batch-search/output/daytrade_results.json").read_text(encoding="utf-8"))
OUT = STAGE_DIR / "output/daytrade_fallback_results.json"
EN_BY_SOURCE = {row["source"]: row for row in EN_RESULTS}
TIMEOUT_MS = 60000


def main() -> None:
    previous = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    missing = [
        row for row in PT_NAMES
        if not EN_BY_SOURCE.get(row["source"], {}).get("editions")
    ]
    with Camoufox(headless=True) as browser:
        page = browser.new_page()
        page.set_default_timeout(TIMEOUT_MS)
        for index, card in enumerate(missing, start=1):
            key = card["source"]
            old = previous.get(key)
            if old and old.get("status") not in {"blocked", "error"}:
                continue
            result = search_store(page, "daytrade", card["portuguese"], timeout_ms=TIMEOUT_MS)
            result.update({"source": key, "english": card["english"], "portuguese": card["portuguese"]})
            previous[key] = result
            OUT.parent.mkdir(parents=True, exist_ok=True)
            OUT.write_text(json.dumps(previous, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"{index}/{len(missing)} {card['english']}: {result['status']}", flush=True)
            time.sleep(6)


if __name__ == "__main__":
    main()
