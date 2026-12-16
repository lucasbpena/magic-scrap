import type { Card, Deck, Entry } from '../types';

export const WUBRG = ['W', 'U', 'B', 'R', 'G'] as const;
export const COLOR_NAMES: Record<string, string> = {
  W: 'White',
  U: 'Blue',
  B: 'Black',
  R: 'Red',
  G: 'Green',
  C: 'Colorless',
};
export const TYPE_ORDER = ['Creature', 'Planeswalker', 'Battle', 'Instant', 'Sorcery', 'Artifact', 'Enchantment', 'Land', 'Other'];
export const ROLE_ORDER = ['ramp', 'draw', 'removal', 'wipe', 'tutor', 'counter', 'protection', 'recursion'];
export const ROLE_LABELS: Record<string, string> = {
  ramp: 'Ramp',
  draw: 'Card draw',
  removal: 'Removal',
  wipe: 'Board wipes',
  tutor: 'Tutors',
  counter: 'Counterspells',
  protection: 'Protection',
  recursion: 'Recursion',
};
/** Common Commander deck template (ramp/draw/removal/wipes). */
export const ROLE_TARGETS: Record<string, number> = { ramp: 10, draw: 10, removal: 8, wipe: 2 };

export const sortColors = (colors: Iterable<string>) =>
  [...new Set(colors)].filter((c) => 'WUBRG'.includes(c)).sort((a, b) => 'WUBRG'.indexOf(a) - 'WUBRG'.indexOf(b)).join('');

export const frontType = (c: Card) => (c.faces[0]?.type_line || c.type_line).split(' // ')[0];
export const isLand = (c: Card) => /\bLand\b/.test(frontType(c));
export const isCreature = (c: Card) => /\bCreature\b/.test(frontType(c));
export const isMdfcLand = (c: Card) => !isLand(c) && c.faces.length > 1 && /\bLand\b/.test(c.faces[1].type_line);
export const manaCost = (c: Card) => c.mana_cost || c.faces[0]?.mana_cost || '';
export const priceUsd = (c: Card) => c.prices.usd ?? c.prices.usd_foil ?? null;

export function primaryType(c: Card): string {
  const t = frontType(c);
  if (/\bLand\b/.test(t)) return 'Land';
  for (const type of TYPE_ORDER) if (t.includes(type)) return type;
  return 'Other';
}

export const mvBucket = (c: Card) => Math.min(Math.floor(c.cmc), 7);
export const mvLabel = (b: number) => (b >= 7 ? '7+' : String(b));

/** Colored mana symbols in a cost; hybrid symbols count half for each color. */
export function pips(cost: string): Record<string, number> {
  const out: Record<string, number> = { W: 0, U: 0, B: 0, R: 0, G: 0, C: 0 };
  for (const m of cost.matchAll(/\{([^}]+)\}/g)) {
    const parts = m[1].split('/').filter((p) => p.length === 1 && 'WUBRGC'.includes(p));
    for (const p of parts) out[p] += 1 / parts.length;
  }
  return out;
}

export const canBeCommander = (c: Card) =>
  (/\bLegendary\b/.test(frontType(c)) && /\bCreature\b/.test(frontType(c))) || /can be your commander/i.test(c.oracle_text);

const unlimitedCopies = (c: Card) =>
  /\bBasic\b.*\bLand\b/.test(c.type_line) || /A deck can have (any number|up to \w+) cards named/i.test(c.oracle_text);

// ------------------------------------------------------------------ grouping

export type GroupMode = 'category' | 'type' | 'mv' | 'color' | 'role';
export type SortMode = 'mv' | 'name' | 'price' | 'type';

export interface Group {
  key: string;
  label: string;
  entries: Entry[];
  count: number;
  price: number;
}

export function groupKeys(e: Entry, mode: GroupMode): string[] {
  const c = e.card!;
  if (e.board === 'commander') return ['Commander'];
  if (e.board === 'maybe') return ['Maybeboard'];
  switch (mode) {
    case 'category':
      return [e.category || primaryType(c)];
    case 'type':
      return [primaryType(c)];
    case 'mv':
      return [isLand(c) ? 'Lands' : `MV ${mvLabel(mvBucket(c))}`];
    case 'color': {
      if (isLand(c)) return ['Lands'];
      const colors = c.colors || '';
      if (colors.length > 1) return ['Multicolor'];
      return [colors ? COLOR_NAMES[colors] : 'Colorless'];
    }
    case 'role': {
      if (isLand(c)) return ['Lands'];
      return c.roles.length ? c.roles.map((r) => ROLE_LABELS[r] ?? r) : ['No role tag'];
    }
  }
}

function groupRank(key: string, mode: GroupMode): [number, string] {
  if (key === 'Commander') return [-1, ''];
  if (key === 'Maybeboard') return [999, ''];
  if (key === 'Lands') return [900, ''];
  switch (mode) {
    case 'category':
    case 'type': {
      const i = TYPE_ORDER.indexOf(key);
      if (key === 'Land') return [800, ''];
      return i >= 0 ? [i, ''] : [50, key.toLowerCase()];
    }
    case 'mv':
      return [Number(key.replace(/\D/g, '')) || 0, ''];
    case 'color': {
      const order = ['White', 'Blue', 'Black', 'Red', 'Green', 'Multicolor', 'Colorless'];
      return [order.indexOf(key), ''];
    }
    case 'role': {
      const i = ROLE_ORDER.map((r) => ROLE_LABELS[r]).indexOf(key);
      return [i >= 0 ? i : 100, ''];
    }
  }
}

export function sortEntries(entries: Entry[], sort: SortMode): Entry[] {
  const byName = (a: Entry, b: Entry) => a.name.localeCompare(b.name);
  const cmp: Record<SortMode, (a: Entry, b: Entry) => number> = {
    name: byName,
    mv: (a, b) => a.card!.cmc - b.card!.cmc || byName(a, b),
    price: (a, b) => (priceUsd(b.card!) ?? -1) - (priceUsd(a.card!) ?? -1) || byName(a, b),
    type: (a, b) => TYPE_ORDER.indexOf(primaryType(a.card!)) - TYPE_ORDER.indexOf(primaryType(b.card!)) || byName(a, b),
  };
  return [...entries].sort(cmp[sort]);
}

export function groupEntries(entries: Entry[], mode: GroupMode, sort: SortMode, showMaybe: boolean): Group[] {
  const groups = new Map<string, Entry[]>();
  for (const e of entries) {
    if (!e.card || (e.board === 'maybe' && !showMaybe)) continue;
    for (const key of groupKeys(e, mode)) {
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key)!.push(e);
    }
  }
  return [...groups.entries()]
    .sort(([a], [b]) => {
      const [ra, sa] = groupRank(a, mode);
      const [rb, sb] = groupRank(b, mode);
      return ra - rb || sa.localeCompare(sb);
    })
    .map(([key, list]) => ({
      key,
      label: key,
      entries: sortEntries(list, sort),
      count: list.reduce((s, e) => s + e.qty, 0),
      price: list.reduce((s, e) => s + (priceUsd(e.card!) ?? 0) * e.qty, 0),
    }));
}

/** Every category name in use plus the type defaults, for the category picker. */
export function categoryNames(deck: Deck): string[] {
  const used = deck.entries.filter((e) => e.category).map((e) => e.category);
  return [...new Set([...TYPE_ORDER.filter((t) => t !== 'Other'), ...used])];
}

// ------------------------------------------------------------------ stats

export interface CurvePoint {
  bucket: number;
  label: string;
  creature: number;
  other: number;
  names: string[];
}

export interface DeckStats {
  commanders: Entry[];
  main: Entry[];
  maybe: Entry[];
  total: number;
  library: number;
  identity: string;
  lands: number;
  mdfcLands: number;
  nonlands: number;
  avgMv: number;
  curve: CurvePoint[];
  types: { type: string; count: number }[];
  pips: Record<string, number>;
  landSources: Record<string, number>;
  rockSources: Record<string, number>;
  roles: Record<string, number>;
  cheapRampDraw: number;
  suggestedLands: number;
  priceUsd: number;
  missingUsd: number;
  priceBrl: number;
  brlCards: number;
  gameChangers: Entry[];
  priciest: Entry[];
}

const sumQty = (list: Entry[]) => list.reduce((s, e) => s + e.qty, 0);

export function computeStats(deck: Deck): DeckStats {
  const valid = deck.entries.filter((e) => e.card);
  const commanders = valid.filter((e) => e.board === 'commander');
  const main = valid.filter((e) => e.board === 'main');
  const maybe = valid.filter((e) => e.board === 'maybe');
  const play = [...commanders, ...main];
  const identity = sortColors((commanders.length ? commanders : play).flatMap((e) => [...e.card!.color_identity]));
  const producible = new Set([...identity, 'C']);

  const curve: CurvePoint[] = Array.from({ length: 8 }, (_, b) => ({ bucket: b, label: mvLabel(b), creature: 0, other: 0, names: [] }));
  const typeCounts = new Map<string, number>();
  const pipTotals: Record<string, number> = { W: 0, U: 0, B: 0, R: 0, G: 0, C: 0 };
  const landSources: Record<string, number> = { W: 0, U: 0, B: 0, R: 0, G: 0, C: 0 };
  const rockSources: Record<string, number> = { W: 0, U: 0, B: 0, R: 0, G: 0, C: 0 };
  const roles: Record<string, number> = Object.fromEntries(ROLE_ORDER.map((r) => [r, 0]));
  let lands = 0;
  let mdfcLands = 0;
  let mvSum = 0;
  let nonlands = 0;
  let cheapRampDraw = 0;

  for (const e of play) {
    const c = e.card!;
    const type = primaryType(c);
    typeCounts.set(type, (typeCounts.get(type) ?? 0) + e.qty);
    const produced = [...c.produced_mana].filter((m) => producible.has(m));
    if (isLand(c)) {
      lands += e.qty;
      for (const m of produced) landSources[m] += e.qty;
      continue;
    }
    if (isMdfcLand(c)) mdfcLands += e.qty;
    nonlands += e.qty;
    mvSum += c.cmc * e.qty;
    const point = curve[mvBucket(c)];
    if (isCreature(c)) point.creature += e.qty;
    else point.other += e.qty;
    point.names.push(e.qty > 1 ? `${e.qty}× ${e.name}` : e.name);
    const p = pips(manaCost(c));
    for (const k of Object.keys(pipTotals)) pipTotals[k] += p[k] * e.qty;
    if (c.roles.includes('ramp')) for (const m of produced) rockSources[m] += e.qty;
    for (const r of c.roles) if (r in roles) roles[r] += e.qty;
    if (c.cmc <= 2 && (c.roles.includes('ramp') || c.roles.includes('draw'))) cheapRampDraw += e.qty;
  }

  const avgMv = nonlands ? mvSum / nonlands : 0;
  const withPrice = (list: Entry[]) => list.filter((e) => priceUsd(e.card!) !== null);
  return {
    commanders,
    main,
    maybe,
    total: sumQty(play),
    library: sumQty(main),
    identity,
    lands,
    mdfcLands,
    nonlands,
    avgMv,
    curve,
    types: TYPE_ORDER.filter((t) => typeCounts.has(t)).map((t) => ({ type: t, count: typeCounts.get(t)! })),
    pips: pipTotals,
    landSources,
    rockSources,
    roles,
    cheapRampDraw,
    // Frank Karsten's Commander land-count regression.
    suggestedLands: Math.round(31.42 + 3.13 * avgMv - 0.28 * cheapRampDraw),
    priceUsd: play.reduce((s, e) => s + (priceUsd(e.card!) ?? 0) * e.qty, 0),
    missingUsd: play.length - withPrice(play).length,
    priceBrl: play.reduce((s, e) => s + (e.card!.lgs?.price ?? 0) * e.qty, 0),
    brlCards: play.filter((e) => e.card!.lgs).length,
    gameChangers: play.filter((e) => e.card!.game_changer),
    priciest: [...withPrice(play)].sort((a, b) => priceUsd(b.card!)! - priceUsd(a.card!)!).slice(0, 8),
  };
}

// ------------------------------------------------------------------ rules

export interface Issue {
  level: 'error' | 'warning' | 'info';
  title: string;
  detail?: string;
  cards?: string[];
}

const PARTNER_KEYWORDS = ['Partner', 'Partner with', 'Friends forever', "Doctor's companion"];

export function validate(deck: Deck, stats: DeckStats): Issue[] {
  const issues: Issue[] = [];
  const cmdCards = stats.commanders.map((e) => e.card!);
  const cmdCount = sumQty(stats.commanders);

  if (cmdCount === 0) {
    issues.push({ level: 'error', title: 'No commander', detail: 'Drag a legendary creature into the Commander column or use “Set as commander”.' });
  } else if (cmdCount > 2) {
    issues.push({ level: 'error', title: `${cmdCount} commanders`, detail: 'A deck has one commander, or two with Partner / Background.' });
  }
  const notEligible = cmdCards.filter((c) => !canBeCommander(c) && !/\bBackground\b/.test(c.type_line));
  if (notEligible.length) {
    issues.push({ level: 'error', title: 'Not a legal commander', detail: 'Commanders must be legendary creatures (or say “can be your commander”).', cards: notEligible.map((c) => c.name) });
  }
  if (cmdCards.length === 2) {
    const [a, b] = cmdCards;
    const hasKw = (c: Card, kws: string[]) => c.keywords.some((k) => kws.includes(k));
    const partners = hasKw(a, PARTNER_KEYWORDS) && hasKw(b, PARTNER_KEYWORDS);
    const background =
      (a.keywords.includes('Choose a background') || /Choose a Background/i.test(a.oracle_text)) && /\bBackground\b/.test(b.type_line) ||
      (b.keywords.includes('Choose a background') || /Choose a Background/i.test(b.oracle_text)) && /\bBackground\b/.test(a.type_line);
    if (!partners && !background) {
      issues.push({ level: 'warning', title: 'Check the commander pair', detail: 'Two commanders need Partner, Friends forever, Doctor’s companion or Choose a Background.', cards: [a.name, b.name] });
    }
  }

  if (stats.total !== 100) {
    const diff = stats.total - 100;
    issues.push({
      level: diff > 0 ? 'error' : 'warning',
      title: diff > 0 ? `${diff} card${diff === 1 ? '' : 's'} over 100` : `${-diff} card${diff === -1 ? '' : 's'} short of 100`,
      detail: `${stats.total} cards including the commander${cmdCount > 1 ? 's' : ''}.`,
    });
  }

  const byOracle = new Map<string, { name: string; qty: number; card: Card }>();
  for (const e of [...stats.commanders, ...stats.main]) {
    const prev = byOracle.get(e.oracle_id);
    byOracle.set(e.oracle_id, { name: e.name, qty: (prev?.qty ?? 0) + e.qty, card: e.card! });
  }
  const dupes = [...byOracle.values()].filter((x) => x.qty > 1 && !unlimitedCopies(x.card));
  if (dupes.length) {
    issues.push({ level: 'error', title: 'Singleton broken', detail: 'Only basic lands (and cards that say so) may have more than one copy.', cards: dupes.map((d) => `${d.qty}× ${d.name}`) });
  }

  if (cmdCount) {
    const allowed = new Set(stats.identity);
    const off = stats.main.filter((e) => [...e.card!.color_identity].some((c) => !allowed.has(c)));
    if (off.length) {
      issues.push({ level: 'error', title: 'Outside color identity', detail: `Commander identity is ${stats.identity || 'colorless'}.`, cards: off.map((e) => e.name) });
    }
  }

  const banned = [...stats.commanders, ...stats.main].filter((e) => e.card!.legal_commander === 'banned');
  if (banned.length) issues.push({ level: 'error', title: 'Banned in Commander', cards: banned.map((e) => e.name) });
  const illegal = [...stats.commanders, ...stats.main].filter((e) => e.card!.legal_commander === 'not_legal');
  if (illegal.length) issues.push({ level: 'error', title: 'Not legal in Commander', detail: 'Digital-only, silver-border or other non-tournament cards.', cards: illegal.map((e) => e.name) });

  const gc = stats.gameChangers.length;
  issues.push({
    level: 'info',
    title: gc === 0 ? 'No game changers' : `${gc} game changer${gc === 1 ? '' : 's'}`,
    detail: gc === 0 ? 'Fits brackets 1–2 on this count.' : gc <= 3 ? 'Bracket 3 allows up to three.' : 'More than three means bracket 4 or higher.',
    cards: stats.gameChangers.map((e) => e.name),
  });

  if (stats.nonlands > 0 && Math.abs(stats.lands - stats.suggestedLands) >= 3) {
    issues.push({
      level: 'warning',
      title: `${stats.lands} lands`,
      detail: `Karsten's estimate for this curve is about ${stats.suggestedLands} (avg MV ${stats.avgMv.toFixed(2)}, ${stats.cheapRampDraw} cheap ramp/draw).`,
    });
  }
  return issues;
}

// ------------------------------------------------------------------ probability

function comb(n: number, k: number): number {
  if (k < 0 || k > n) return 0;
  let r = 1;
  for (let i = 1; i <= k; i++) r = (r * (n - k + i)) / i;
  return r;
}

/** P(exactly k successes in n draws from N cards with K successes). */
export const hyper = (N: number, K: number, n: number, k: number) => (N > 0 ? (comb(K, k) * comb(N - K, n - k)) / comb(N, n) : 0);

export function atLeast(N: number, K: number, n: number, k: number): number {
  let s = 0;
  for (let i = k; i <= Math.min(n, K); i++) s += hyper(N, K, n, i);
  return Math.min(1, s);
}

export function shuffledLibrary(deck: Deck): Card[] {
  const lib: Card[] = [];
  for (const e of deck.entries) if (e.board === 'main' && e.card) for (let i = 0; i < e.qty; i++) lib.push(e.card);
  for (let i = lib.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [lib[i], lib[j]] = [lib[j], lib[i]];
  }
  return lib;
}

export const fmtUsd = (n: number) => `$${n.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
export const fmtBrl = (n: number) => `R$ ${n.toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
export const pct = (x: number) => `${Math.round(x * 100)}%`;
