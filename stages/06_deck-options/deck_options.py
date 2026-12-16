"""Build complete, playable Commander deck options per budget from the priced card pool.

Run from the workspace root:
    uv run --group analysis --group app stages/06_deck-options/deck_options.py \
        --prices stages/04_csv-prices/output/edh-sidar-prices.csv \
        --extra stages/04_csv-prices/output/precon-sidar-prices.csv \
        --commander "Sidar Jabari of Zhalfir" --tribe Knight --budgets 300 600 1200 --to-app

For each budget an exact MILP (scipy.optimize.milp / HiGHS) picks the 99 cards that maximize
`inclusion + SYNERGY_WEIGHT * synergy` (EDHREC: how many of this commander's decks run the card, and how
specific it is to the commander) subject to a real deck structure:
  * exactly LANDS lands (basics at BASIC_PRICE each) with enough sources of every commander color,
  * role minimums from Scryfall Tagger tags (ramp, draw, removal, wipes, protection),
  * a tribal core (`--tribe`, e.g. Knight) for commanders that care about a creature type,
  * a curve cap (average mana value, few 6+ drops, enough 0-2 drops),
  * a game-changer cap per Commander bracket,
  * accumulated price (cheapest in-stock LGS listing) <= budget. Cards with no in-stock listing are skipped.

Outputs in `output/`: one import-ready decklist per budget (`<slug>-r<budget>.txt`, with `// Category`
headers the deckbuilder understands) and `options.md` comparing them. `--to-app` also saves each option as
a deck in the deckbuilder (`data/decks.sqlite`), replacing an earlier option deck with the same name.
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from _shared import scryfall  # noqa: E402

OUTPUT_DIR = Path(__file__).resolve().parent / "output"
BASICS = {"W": "Plains", "U": "Island", "B": "Swamp", "R": "Mountain", "G": "Forest"}
BASIC_PRICE = 1.0  # R$ per basic land (same as Stage 05)
SYNERGY_WEIGHT = 0.3
ROLE_MIN = {"ramp": 10, "draw": 8, "removal": 8, "wipe": 2, "protection": 3}
CATEGORY_BY_ROLE = [  # first matching role names the category of a non-creature card
    ("wipe", "Board Wipes"), ("removal", "Removal"), ("ramp", "Ramp"), ("draw", "Card Draw"),
    ("tutor", "Tutors"), ("counter", "Counterspells"), ("protection", "Protection"), ("recursion", "Recursion"),
]


@dataclass
class Card:
    name: str
    price: float
    store: str
    url: str
    inclusion: float
    synergy: float
    type_line: str
    cmc: float
    produced: str
    identity: str
    roles: list[str]
    game_changer: bool
    legal: bool
    oracle: str = ""
    mana_cost: str = ""
    sources: set[str] = field(default_factory=set)

    @property
    def front(self) -> str:
        return self.type_line.split(" // ")[0]

    @property
    def is_land(self) -> bool:
        return bool(re.search(r"\bLand\b", self.front))

    @property
    def is_creature(self) -> bool:
        return "Creature" in self.front

    @property
    def score(self) -> float:
        return self.inclusion + SYNERGY_WEIGHT * self.synergy


def _float(v: str | None) -> float | None:
    try:
        return float(v) if v not in (None, "") else None
    except ValueError:
        return None


def load_pool(price_csvs: list[Path], commander: str) -> tuple[list[Card], list[str], scryfall.sqlite3.Row]:
    """Priced, in-stock, legal candidates (first CSV wins for EDHREC stats; any CSV can supply a price)."""
    rows: dict[str, dict[str, str]] = {}
    for path in price_csvs:
        with path.open(encoding="utf-8", newline="") as fh:
            for r in csv.DictReader(fh):
                prev = rows.get(r["name"])
                if prev is None:
                    rows[r["name"]] = {**r, "_src": path.name}
                elif not prev.get("best_price") and r.get("best_price"):
                    prev.update(best_price=r["best_price"], best_store=r.get("best_store", ""), best_url=r.get("best_url", ""))
    conn = scryfall.connect()
    db = scryfall.resolve_names(conn, list(rows) + [commander])
    cmd_row = db[commander]
    roles = scryfall.roles_for(conn, db.values())
    identity = set(cmd_row["color_identity"])
    pool, unpriced = [], []
    for name, r in rows.items():
        row = db.get(name)
        if row is None or row["oracle_id"] == cmd_row["oracle_id"] or row["type_line"].startswith("Basic Land"):
            continue
        if not set(row["color_identity"]) <= identity:
            continue
        price = _float(r.get("best_price"))
        if price is None:
            unpriced.append(name)
            continue
        card = Card(
            name=row["name"], price=price, store=r.get("best_store", ""), url=r.get("best_url", ""),
            inclusion=_float(r.get("inclusion")) or 0.0, synergy=_float(r.get("synergy")) or 0.0,
            type_line=row["type_line"] or "", cmc=float(row["cmc"] or 0), produced=row["produced_mana"] or "",
            identity=row["color_identity"] or "", roles=roles.get(row["oracle_id"], []),
            game_changer=bool(row["game_changer"]), legal=row["legal_commander"] == "legal",
            oracle=row["oracle_text"] or "", mana_cost=row["mana_cost"] or "",
        )
        if card.legal:
            card.sources = land_sources(card, identity) if card.is_land else set()
            pool.append(card)
    conn.close()
    return pool, unpriced, cmd_row


LAND_TYPES = {"Plains": "W", "Island": "U", "Swamp": "B", "Mountain": "R", "Forest": "G"}


def land_sources(card: Card, identity: set[str]) -> set[str]:
    """Colors a land can provide: what it taps for, or what it fetches (Scryfall lists no produced mana
    for fetch lands). Generic basic-land fetchers (Evolving Wilds) count for every commander color."""
    colors = set(card.produced) & identity
    fetch = re.search(r"[Ss]earch your library for (?:an? |up to \w+ )?([^.]*?)card", card.oracle)
    if fetch:
        named = {LAND_TYPES[t] for t in LAND_TYPES if t in fetch.group(1)}
        colors |= (named & identity) if named else (identity if "basic land" in fetch.group(1) else set())
    return colors


@dataclass
class Plan:
    budget: float
    bracket_gc: int
    picks: list[Card]
    basics: dict[str, int]

    @property
    def cost(self) -> float:
        return sum(c.price for c in self.picks) + BASIC_PRICE * sum(self.basics.values())


def solve(pool: list[Card], colors: str, budget: float | None, max_gc: int, lands: int, tribe: str | None,
          tribe_min: int, sources_min: dict[str, int], minimize_cost: bool = False, price_weight: float = 0.0) -> Plan | None:
    n, colors = len(pool), [c for c in colors]
    nb = len(colors)
    nv = n + nb  # card picks, then one integer count per basic land type
    A, lo, hi = [], [], []

    def add(row: np.ndarray, low: float, high: float) -> None:
        A.append(row)
        lo.append(low)
        hi.append(high)

    vec = lambda f: np.array([f(c) for c in pool] + [0.0] * nb, dtype=float)  # noqa: E731
    basics_row = np.array([0.0] * n + [1.0] * nb)
    add(vec(lambda c: 1) + basics_row, 99, 99)
    add(vec(lambda c: c.is_land) + basics_row, lands, lands)
    for i, col in enumerate(colors):
        row = vec(lambda c: c.is_land and col in c.sources)
        row[n + i] = 1
        add(row, sources_min.get(col, 0), np.inf)
    nonland = 99 - lands
    for role, k in ROLE_MIN.items():
        add(vec(lambda c: (not c.is_land) and role in c.roles), k, np.inf)
    if tribe:
        add(vec(lambda c: c.is_creature and tribe in c.type_line), tribe_min, np.inf)
    add(vec(lambda c: c.cmc if not c.is_land else 0), 0, 3.3 * nonland)
    add(vec(lambda c: (not c.is_land) and c.cmc >= 6), 0, 4)
    add(vec(lambda c: (not c.is_land) and c.cmc <= 2), 16, np.inf)
    add(vec(lambda c: c.is_land and not c.sources), 0, 3)  # colorless utility lands
    add(vec(lambda c: c.game_changer), 0, max_gc)
    cost = vec(lambda c: c.price) + basics_row * BASIC_PRICE
    if budget is not None:
        add(cost, 0, budget)
    if minimize_cost:
        objective = cost
    else:  # max score; a tiny price term prefers the cheaper of two equal cards
        objective = -(vec(lambda c: c.score) - (price_weight or 1e-4) * cost)
    res = milp(
        c=objective,
        constraints=LinearConstraint(np.array(A), lo, hi),
        integrality=np.ones(nv),
        bounds=Bounds(np.zeros(nv), np.array([1.0] * n + [float(lands)] * nb)),
        options={"time_limit": 60},
    )
    if res.x is None or res.status not in (0, 1):
        return None
    x = np.round(res.x).astype(int)
    picks = [pool[i] for i in range(n) if x[i]]
    basics = {col: int(x[n + i]) for i, col in enumerate(colors) if x[n + i]}
    return Plan(budget or 0, max_gc, picks, basics)


def pips(cost: str) -> dict[str, float]:
    """Colored symbols in a mana cost; hybrid counts half for each color."""
    out: dict[str, float] = {}
    for sym in re.findall(r"\{([^}]+)\}", cost):
        parts = [p for p in sym.split("/") if p in "WUBRG" and len(p) == 1]
        for p in parts:
            out[p] = out.get(p, 0) + 1 / len(parts)
    return out


def rebalance_basics(plan: Plan, colors: str, sources_min: dict[str, int]) -> None:
    """The solver treats every basic alike; hand each one to the color with the fewest sources per
    mana symbol in this deck (keeping the per-color minimums)."""
    total = sum(plan.basics.values())
    if not total:
        return
    demand = {c: 0.5 for c in colors}
    for card in plan.picks:
        for c, k in pips(card.mana_cost).items():
            if c in demand:
                demand[c] += k
    have = {c: sum(1 for x in plan.picks if x.is_land and c in x.sources) for c in colors}
    basics = {c: 0 for c in colors}
    for _ in range(total):
        short = [c for c in colors if have[c] + basics[c] < sources_min.get(c, 0)]
        pick = short[0] if short else min(colors, key=lambda c: (have[c] + basics[c]) / demand[c])
        basics[pick] += 1
    if all(have[c] + basics[c] >= sources_min.get(c, 0) for c in colors):
        plan.basics = {c: k for c, k in basics.items() if k}


def best_value(pool: list[Card], colors: str, lands: int, tribe: str | None, tribe_min: int,
               sources_min: dict[str, int], max_gc: int) -> Plan | None:
    """Deck with the highest score per real (Dinkelbach: max score - lambda*cost, lambda <- score/cost)."""
    lam, plan = 0.0, None
    for _ in range(30):
        nxt = solve(pool, colors, None, max_gc, lands, tribe, tribe_min, sources_min, price_weight=lam or 1e-4)
        if nxt is None:
            return plan
        ratio = sum(c.score for c in nxt.picks) / nxt.cost
        plan = nxt
        if abs(ratio - lam) < 1e-6:
            break
        lam = ratio
    return plan


def category(card: Card, tribe: str | None) -> str:
    if card.is_land:
        return "Lands"
    if card.is_creature:
        return f"{tribe}s" if tribe and tribe in card.type_line else "Creatures"
    for role, label in CATEGORY_BY_ROLE:
        if role in card.roles:
            return label
    return "Synergy"


def decklist(plan: Plan, commander: str, tribe: str | None) -> str:
    groups: dict[str, list[str]] = {}
    for c in sorted(plan.picks, key=lambda c: (c.cmc, c.name)):
        groups.setdefault(category(c, tribe), []).append(f"1 {c.name}")
    for col, k in plan.basics.items():
        groups.setdefault("Lands", []).append(f"{k} {BASICS[col]}")
    order = [f"{tribe}s" if tribe else "", "Creatures"] + [label for _, label in CATEGORY_BY_ROLE] + ["Synergy", "Lands"]
    lines = ["// Commander", f"1 {commander}", ""]
    for key in order:
        if key in groups:
            lines += [f"// {key}", *groups.pop(key), ""]
    return "\n".join(lines).strip() + "\n"


def describe(plan: Plan, tribe: str | None, colors: str) -> dict[str, object]:
    spells = [c for c in plan.picks if not c.is_land]
    role_counts = {r: sum(1 for c in spells if r in c.roles) for r in ("ramp", "draw", "removal", "wipe", "protection", "recursion", "tutor")}
    lands = [c for c in plan.picks if c.is_land]
    return {
        "cost": plan.cost,
        "score": sum(c.score for c in plan.picks),
        "avg_mv": sum(c.cmc for c in spells) / max(1, len(spells)),
        "tribe": sum(1 for c in spells if c.is_creature and tribe and tribe in c.type_line),
        "creatures": sum(1 for c in spells if c.is_creature),
        "game_changers": [c.name for c in plan.picks if c.game_changer],
        "roles": role_counts,
        "sources": {col: sum(1 for c in lands if col in c.sources) + plan.basics.get(col, 0) for col in colors},
        "nonbasic_lands": len(lands),
        "top_buys": sorted(plan.picks, key=lambda c: -c.price)[:5],
    }


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.split(",")[0].lower()).strip("-")


def save_to_app(name: str, text: str, description: str) -> tuple[int, list[str]]:
    from app.backend import decks

    dconn, cconn = decks.connect(), scryfall.connect()
    try:
        for row in dconn.execute("SELECT id FROM decks WHERE name=?", (name,)).fetchall():
            dconn.execute("DELETE FROM decks WHERE id=?", (row["id"],))
        deck_id = decks.create_deck(dconn, name, description)
        missing = decks.import_items(dconn, cconn, deck_id, decks.parse_decklist(text))
        dconn.commit()
        return deck_id, missing
    finally:
        dconn.close()
        cconn.close()


def main() -> int:
    ap = argparse.ArgumentParser(description="Build playable Commander deck options per budget.")
    ap.add_argument("--prices", type=Path, required=True, help="Stage 04 priced EDHREC CSV (card pool + R$ prices)")
    ap.add_argument("--extra", type=Path, nargs="*", default=[], help="More priced CSVs (e.g. the precon) as extra candidates")
    ap.add_argument("--commander", required=True)
    ap.add_argument("--tribe", default=None, help="Creature type the commander cares about (e.g. Knight)")
    ap.add_argument("--tribe-min", type=int, default=26)
    ap.add_argument("--budgets", type=float, nargs="+", default=[200, 400, 800])
    ap.add_argument("--lands", type=int, default=37)
    ap.add_argument("--sources", nargs="*", default=[], help="Minimum land sources per color, e.g. W=17 U=11 B=16 (default 15)")
    ap.add_argument("--max-gc", type=int, default=3, help="Most game changers per deck (3 = bracket 3, 0 = bracket 2)")
    ap.add_argument("--to-app", action="store_true", help="Save every option as a deck in the deckbuilder")
    args = ap.parse_args()

    pool, unpriced, cmd = load_pool([args.prices, *args.extra], args.commander)
    colors = "".join(c for c in "WUBRG" if c in cmd["color_identity"])
    sources_min = {c: 15 for c in colors}
    for item in args.sources:
        col, _, k = item.partition("=")
        sources_min[col.upper()] = int(k)
    print(f"{len(pool)} in-stock candidates, {len(unpriced)} out of stock everywhere; sources {sources_min}")

    cheapest = solve(pool, colors, None, 0, args.lands, args.tribe, args.tribe_min, sources_min, minimize_cost=True)
    best = solve(pool, colors, None, 99, args.lands, args.tribe, args.tribe_min, sources_min)
    if cheapest is None or best is None:
        print("No deck satisfies the structure with this pool; lower --tribe-min or ROLE_MIN.", file=sys.stderr)
        return 1
    print(f"Cheapest playable deck: R$ {cheapest.cost:,.2f}; best deck, no budget: R$ {best.cost:,.2f}")

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    slug = slugify(args.commander)
    tiers = [("value", args.max_gc)] + [(b, args.max_gc) for b in args.budgets] + [(None, args.max_gc)]
    report = [f"# Deck options - {cmd['name']}", "",
              f"Pool: {len(pool)} in-stock cards from {', '.join(p.name for p in [args.prices, *args.extra])}; "
              f"{len(unpriced)} pool cards are out of stock at every shop and were skipped. "
              f"Every option: commander + 99, {args.lands} lands, ramp/draw/removal/wipes/protection minimums "
              f"{ROLE_MIN}, at most 3 colorless utility lands, land sources >= {sources_min}, at most {args.max_gc} game changers, {args.tribe or 'no'} tribal core >= {args.tribe_min if args.tribe else 0}, avg MV <= 3.3. "
              f"Prices are the cheapest in-stock LGS listing (R$), commander not included.", "",
              "| Option | Cost | Score | Avg MV | " + (f"{args.tribe}s | " if args.tribe else "") + "Ramp | Draw | Removal | Wipes | Protection | Game changers | Sources " + "/".join(colors) + " |",
              "|---|---|---|---|" + ("---|" if args.tribe else "") + "---|---|---|---|---|---|---|"]
    details = []
    for budget, gc in tiers:
        if budget == "value":
            plan = best_value(pool, colors, args.lands, args.tribe, args.tribe_min, sources_min, gc)
            label = "Best value (score per R$)"
        else:
            plan = best if budget is None else solve(pool, colors, budget, gc, args.lands, args.tribe, args.tribe_min, sources_min)
            label = "No budget" if budget is None else f"R$ {budget:,.0f}"
        if plan is None:
            print(f"{label}: infeasible (cheapest is R$ {cheapest.cost:,.2f})")
            continue
        rebalance_basics(plan, colors, sources_min)
        d = describe(plan, args.tribe, colors)
        name = f"{cmd['name'].split(',')[0]} - {label}"
        text = decklist(plan, cmd["name"], args.tribe)
        fname = f"{slug}-{'max' if budget is None else 'value' if budget == 'value' else f'r{int(budget)}'}.txt"
        (OUTPUT_DIR / fname).write_text(text, encoding="utf-8")
        r = d["roles"]
        report.append(
            f"| [{name}]({fname}) | R$ {d['cost']:,.2f} | {d['score']:.1f} | {d['avg_mv']:.2f} | "
            + (f"{d['tribe']} | " if args.tribe else "")
            + f"{r['ramp']} | {r['draw']} | {r['removal']} | {r['wipe']} | {r['protection']} | {len(d['game_changers'])} | "
            + "/".join(str(d["sources"][c]) for c in colors) + " |"
        )
        details.append((name, d, plan))
        msg = f"{name}: R$ {d['cost']:,.2f}, score {d['score']:.1f}"
        if args.to_app:
            desc = (f"R$ {d['cost']:,.2f} at the cheapest in-stock LGS listing (commander not included); "
                    f"{len(d['game_changers'])} game changers. Built by stages/06_deck-options.")
            deck_id, missing = save_to_app(name, text, desc)
            msg += f" -> app deck #{deck_id}" + (f" (not found: {missing})" if missing else "")
        print(msg)

    report += ["", "Score = sum over the 99 of (EDHREC inclusion + 0.3 x synergy); higher means closer to what Sidar decks actually play.", ""]
    prev: set[str] = set()
    for name, d, plan in details:
        names = {c.name for c in plan.picks}
        report += [f"## {name}", "",
                   f"- Cost R$ {d['cost']:,.2f}; {d['creatures']} creatures ({d['tribe']} {args.tribe or ''}s), {d['nonbasic_lands']} nonbasic lands + basics {plan.basics}",
                   f"- Game changers: {', '.join(d['game_changers']) or 'none'}",
                   "- Most expensive: " + ", ".join(f"{c.name} (R$ {c.price:,.2f}, {c.store})" for c in d["top_buys"])]
        if prev:
            report.append(f"- Versus the previous option: +{len(names - prev)} cards: " + ", ".join(sorted(names - prev)[:20]) + (" ..." if len(names - prev) > 20 else ""))
        report.append("")
        prev = names
    notable = sorted(unpriced)
    report += ["## Out of stock everywhere (not used)", "", ", ".join(notable), ""]
    (OUTPUT_DIR / "options.md").write_text("\n".join(report), encoding="utf-8")
    print(f"Wrote {OUTPUT_DIR / 'options.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
