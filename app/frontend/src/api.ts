import type { Board, Card, Deck, DeckSummary, SearchResult, Status, SymbolInfo } from './types';

async function req<T>(method: string, url: string, body?: unknown): Promise<T> {
  const res = await fetch(url, {
    method,
    headers: body !== undefined ? { 'Content-Type': 'application/json' } : undefined,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  if (!res.ok) {
    let msg: unknown = res.statusText;
    try {
      msg = (await res.json()).detail ?? msg;
    } catch {
      /* not JSON */
    }
    throw new Error(typeof msg === 'string' ? msg : JSON.stringify(msg));
  }
  const type = res.headers.get('content-type') ?? '';
  return (type.includes('json') ? res.json() : res.text()) as Promise<T>;
}

export interface SearchParams {
  q: string;
  identity: string | null;
  legal: boolean;
  online: boolean;
  order: string;
  page: number;
}

export interface CardPatch {
  qty?: number;
  board?: Board;
  category?: string;
  card_id?: string;
}

export const api = {
  status: () => req<Status>('GET', '/api/status'),
  sync: (force = false) => req<{ started: boolean }>('POST', `/api/sync?force=${force}`),
  reloadLgs: () => req<{ prices: number }>('POST', '/api/lgs/reload'),
  symbols: () => req<Record<string, SymbolInfo>>('GET', '/api/symbols'),
  search: (p: SearchParams) => {
    const u = new URLSearchParams({
      q: p.q,
      legal: String(p.legal),
      online: String(p.online),
      order: p.order,
      page: String(p.page),
    });
    if (p.identity !== null) u.set('identity', p.identity);
    return req<SearchResult>('GET', `/api/cards/search?${u}`);
  },
  printings: (oracleId: string) => req<Card[]>('GET', `/api/cards/${oracleId}/printings`),
  decks: () => req<DeckSummary[]>('GET', '/api/decks'),
  deck: (id: number) => req<Deck>('GET', `/api/decks/${id}`),
  createDeck: (body: { name: string; commander_id?: string | null }) => req<Deck>('POST', '/api/decks', body),
  patchDeck: (id: number, body: { name?: string; description?: string }) => req<Deck>('PATCH', `/api/decks/${id}`, body),
  deleteDeck: (id: number) => req<{ deleted: boolean }>('DELETE', `/api/decks/${id}`),
  duplicateDeck: (id: number) => req<Deck>('POST', `/api/decks/${id}/duplicate`),
  addCard: (id: number, body: { card_id?: string; name?: string; qty?: number; board?: Board; category?: string }) =>
    req<Deck>('POST', `/api/decks/${id}/cards`, body),
  patchEntry: (id: number, entryId: number, body: CardPatch) => req<Deck>('PATCH', `/api/decks/${id}/cards/${entryId}`, body),
  removeEntry: (id: number, entryId: number) => req<Deck>('DELETE', `/api/decks/${id}/cards/${entryId}`),
  renameCategory: (id: number, old: string, next: string) =>
    req<Deck>('POST', `/api/decks/${id}/categories/rename?${new URLSearchParams({ old, new: next })}`),
  exportText: (id: number, categories = true) => req<string>('GET', `/api/decks/${id}/export?categories=${categories}`),
  bookmarkSummary: (id: number, o: BookmarkOptions) => req<BookmarkSummary>('GET', bookmarkUrl(id, 'summary', o)),
  csvs: () => req<{ path: string; rows: number; cards: number }[]>('GET', '/api/workspace/csvs'),
  importDeck: (body: { name?: string; text?: string; csv_path?: string; deck_id?: number }) =>
    req<{ deck: Deck; missing: string[] }>('POST', '/api/import', body),
};

export type ImageSize = 'small' | 'normal' | 'large' | 'art_crop' | 'png';
export const img = (id: string, size: ImageSize = 'normal', face = 0) => `/api/img/${id}?size=${size}&face=${face}`;

export interface BookmarkOptions {
  maybe: boolean;
  scryfall: boolean;
  folder: string;
}

export interface BookmarkSummary {
  folder: string;
  total: number;
  folders: { name: string; links: number; total: number }[];
}

export const bookmarkUrl = (id: number, format: 'html' | 'json' | 'summary', o: BookmarkOptions) => {
  const u = new URLSearchParams({ format, maybe: String(o.maybe), scryfall_links: String(o.scryfall) });
  if (o.folder.trim()) u.set('folder', o.folder.trim());
  return `/api/decks/${id}/bookmarks?${u}`;
};
