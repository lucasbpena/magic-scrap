import { useEffect, useState } from 'react';
import { api } from '../api';
import { fmtUsd } from '../lib/deck';
import { storage, toast } from '../lib/events';
import type { Board, Card, SearchResult } from '../types';
import { CardImage, useDebounced } from './Common';
import { Identity, ManaCost } from './Mana';

export const DRAG_CARD = 'application/x-card-id';
export const DRAG_ENTRY = 'application/x-entry-id';

const EXAMPLES = ['t:creature o:"draw a card" mv<=3', 'role:ramp t:artifact', 'role:removal mv<=2', 'is:commander', 'role:wipe', 'kw:flying pow>=4'];

interface Props {
  identity: string | null;
  hasCommander: boolean;
  inDeck: Set<string>;
  onAdd: (card: Card, board: Board) => void;
  onOpen: (card: Card) => void;
}

export function SearchPanel({ identity, hasCommander, inDeck, onAdd, onOpen }: Props) {
  const [q, setQ] = useState(() => storage.get('search.q', ''));
  const [inIdentity, setInIdentity] = useState(true);
  const [legal, setLegal] = useState(true);
  const [online, setOnline] = useState(false);
  const [order, setOrder] = useState('edhrec');
  const [page, setPage] = useState(1);
  const [result, setResult] = useState<SearchResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [help, setHelp] = useState(false);
  const dq = useDebounced(q, online ? 600 : 250);
  const id = hasCommander && inIdentity ? identity : null;

  useEffect(() => storage.set('search.q', q), [q]);
  useEffect(() => setPage(1), [dq, id, legal, online, order]);
  useEffect(() => {
    if (online && !dq.trim()) {
      setResult(null);
      return;
    }
    let live = true;
    setLoading(true);
    api
      .search({ q: dq, identity: id, legal, online, order, page })
      .then((r) => {
        if (!live) return;
        setResult((prev) => (page > 1 && prev ? { ...r, cards: [...prev.cards, ...r.cards] } : r));
      })
      .catch((e) => live && toast.error(e))
      .finally(() => live && setLoading(false));
    return () => {
      live = false;
    };
  }, [dq, id, legal, online, order, page]);

  return (
    <aside className="search-panel" aria-label="Card search">
      <div className="search-box">
        <input
          className="input search-input"
          type="search"
          placeholder="Search cards — name or t:/o:/mv/role:"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          autoFocus
        />
        <button className="icon-btn" onClick={() => setHelp(!help)} aria-label="Search syntax" title="Search syntax">
          ?
        </button>
      </div>
      {help && (
        <div className="search-help">
          <p>
            Words match the name. Filters: <code>t:</code> type, <code>o:</code> text, <code>mv</code>/<code>pow</code>/<code>tou</code>{' '}
            with <code>= &lt; &gt; &lt;= &gt;=</code>, <code>c:</code> colors, <code>id:</code> identity, <code>r:</code> rarity, <code>s:</code> set,{' '}
            <code>kw:</code> keyword, <code>role:</code> ramp/draw/removal/wipe/tutor/counter/protection/recursion, <code>is:commander</code>,{' '}
            <code>is:gc</code>, <code>usd&lt;=2</code>. Prefix <code>-</code> to negate. “Scryfall” mode passes the full Scryfall syntax online.
          </p>
          <div className="chips">
            {EXAMPLES.map((ex) => (
              <button key={ex} className="chip chip-btn" onClick={() => setQ(ex)}>
                {ex}
              </button>
            ))}
          </div>
        </div>
      )}
      <div className="search-filters">
        {hasCommander && (
          <label className="check" title="Only cards inside the commander's color identity">
            <input type="checkbox" checked={inIdentity} onChange={(e) => setInIdentity(e.target.checked)} />
            <Identity colors={identity ?? ''} size={13} />
          </label>
        )}
        <label className="check">
          <input type="checkbox" checked={legal} onChange={(e) => setLegal(e.target.checked)} />
          Legal
        </label>
        <label className="check" title="Search scryfall.com with full syntax (results are cached locally)">
          <input type="checkbox" checked={online} onChange={(e) => setOnline(e.target.checked)} />
          Scryfall
        </label>
        <select className="select" value={order} onChange={(e) => setOrder(e.target.value)} aria-label="Order">
          <option value="edhrec">Popular</option>
          <option value="name">Name</option>
          <option value="cmc">Mana value</option>
          <option value="usd">Price</option>
          <option value="released">Newest</option>
        </select>
      </div>
      <div className="search-meta muted">
        {loading ? 'Searching…' : result ? `${result.total.toLocaleString()} cards · ${result.source}` : 'Type to search Scryfall'}
      </div>
      <div className="search-results">
        {result?.cards.map((card) => (
          <div key={card.id} className={`result ${inDeck.has(card.oracle_id) ? 'in-deck' : ''}`}>
            <CardImage
              card={card}
              onClick={() => onOpen(card)}
              draggable
              onDragStart={(e) => {
                e.dataTransfer.setData(DRAG_CARD, card.id);
                e.dataTransfer.effectAllowed = 'copy';
              }}
            />
            <div className="result-bar">
              <ManaCost cost={card.mana_cost} size={12} />
              <span className="muted">{card.prices.usd != null ? fmtUsd(card.prices.usd) : ''}</span>
            </div>
            <div className="result-actions">
              <button className="btn btn-primary btn-sm" onClick={() => onAdd(card, 'main')} title="Add to deck">
                + Deck
              </button>
              <button className="btn btn-sm" onClick={() => onAdd(card, 'maybe')} title="Add to maybeboard">
                Maybe
              </button>
            </div>
            {inDeck.has(card.oracle_id) && <span className="badge in-deck-badge">In deck</span>}
          </div>
        ))}
      </div>
      {result && result.cards.length < result.total && (
        <button className="btn load-more" onClick={() => setPage(page + 1)} disabled={loading}>
          Load more
        </button>
      )}
    </aside>
  );
}
