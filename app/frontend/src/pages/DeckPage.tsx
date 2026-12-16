import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { api, img, type CardPatch } from '../api';
import { CardModal } from '../components/CardModal';
import { Segmented } from '../components/Common';
import { DeckView, type ViewMode } from '../components/DeckView';
import { BookmarksDialog, ImportDialog, SampleHand } from '../components/Dialogs';
import { Identity } from '../components/Mana';
import { SearchPanel } from '../components/SearchPanel';
import { StatsPanel, type Highlight } from '../components/StatsPanel';
import { computeStats, fmtBrl, fmtUsd, groupEntries, primaryType, TYPE_ORDER, validate, type GroupMode, type SortMode } from '../lib/deck';
import { storage, toast } from '../lib/events';
import type { Board, Card, Deck, Entry } from '../types';

function usePref<T extends string>(key: string, fallback: T): [T, (v: T) => void] {
  const [v, setV] = useState<T>(() => storage.get(key, fallback) as T);
  return [
    v,
    (next: T) => {
      setV(next);
      storage.set(key, next);
    },
  ];
}

export function DeckPage({ deckId }: { deckId: number }) {
  const [deck, setDeck] = useState<Deck | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [view, setView] = usePref<ViewMode>('deck.view', 'stacks');
  const [groupMode, setGroupMode] = usePref<GroupMode>('deck.group', 'category');
  const [sort, setSort] = usePref<SortMode>('deck.sort', 'mv');
  const [cardWidth, setCardWidth] = usePref<string>('deck.cardWidth', '170');
  const [showSearch, setShowSearch] = usePref<'1' | '0'>('deck.search', '1');
  const [showStats, setShowStats] = usePref<'1' | '0'>('deck.stats', '1');
  const [showMaybe, setShowMaybe] = usePref<'1' | '0'>('deck.maybe', '1');
  const [highlight, setHighlight] = useState<Highlight | null>(null);
  const [modalEntryId, setModalEntryId] = useState<number | null>(null);
  const [modalCard, setModalCard] = useState<Card | null>(null);
  const [handOpen, setHandOpen] = useState(false);
  const [importOpen, setImportOpen] = useState(false);
  const [bookmarksOpen, setBookmarksOpen] = useState(false);
  const [exportText, setExportText] = useState('');
  const [name, setName] = useState('');

  useEffect(() => {
    setDeck(null);
    api.deck(deckId).then(setDeck, (e) => setError(String(e.message ?? e)));
  }, [deckId]);
  useEffect(() => {
    if (deck) setName(deck.name);
  }, [deck?.name]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (deck && view === 'text') api.exportText(deck.id).then(setExportText, toast.error);
  }, [deck, view]);

  const pageRef = useRef<HTMLDivElement>(null);
  const toolbarRef = useRef<HTMLDivElement>(null);
  const loaded = deck !== null;
  useEffect(() => {
    const el = toolbarRef.current;
    const page = pageRef.current;
    if (!el || !page) return;
    const ro = new ResizeObserver(() => page.style.setProperty('--toolbar-h', `${el.offsetHeight}px`));
    ro.observe(el);
    return () => ro.disconnect();
  }, [loaded]);

  const run = useCallback((p: Promise<Deck>) => p.then(setDeck).catch((e) => {
    toast.error(e);
    api.deck(deckId).then(setDeck, () => undefined);
  }), [deckId]);

  const stats = useMemo(() => (deck ? computeStats(deck) : null), [deck]);
  const issues = useMemo(() => (deck && stats ? validate(deck, stats) : []), [deck, stats]);
  const groups = useMemo(() => (deck ? groupEntries(deck.entries, groupMode, sort, showMaybe === '1') : []), [deck, groupMode, sort, showMaybe]);
  const inDeck = useMemo(() => new Set(deck?.entries.filter((e) => e.board !== 'maybe').map((e) => e.oracle_id)), [deck]);

  if (error) return <div className="page-msg">Could not load deck: {error}</div>;
  if (!deck || !stats) return <div className="page-msg muted">Loading deck…</div>;

  const patchLocal = (entryId: number, patch: CardPatch) =>
    setDeck((d) =>
      d && {
        ...d,
        entries: patch.qty === 0 ? d.entries.filter((x) => x.id !== entryId) : d.entries.map((x) => (x.id === entryId ? { ...x, ...patch } : x)),
      },
    );
  const patchEntry = (entry: Entry, patch: CardPatch) => {
    if (patch.card_id === undefined) patchLocal(entry.id, patch);
    run(api.patchEntry(deck.id, entry.id, patch));
  };
  const onQty = (entry: Entry, qty: number) => patchEntry(entry, { qty: Math.max(0, qty) });

  const patchForGroup = (entry: Entry, key: string): CardPatch | null => {
    if (key === 'Commander') return entry.board === 'commander' ? null : { board: 'commander' };
    if (key === 'Maybeboard') return entry.board === 'maybe' ? null : { board: 'maybe' };
    if (groupMode === 'category') {
      const category = key === primaryType(entry.card!) ? '' : key;
      if (entry.board === 'main' && entry.category === category) return null;
      return { board: 'main', category };
    }
    return entry.board === 'main' ? null : { board: 'main' };
  };
  const onDropEntry = (entryId: number, key: string) => {
    const entry = deck.entries.find((e) => e.id === entryId);
    const patch = entry && patchForGroup(entry, key);
    if (entry && patch) patchEntry(entry, patch);
  };
  const addCard = (cardId: string, board: Board, category = '', label?: string) =>
    run(api.addCard(deck.id, { card_id: cardId, board, category })).then(() => label && toast.info(label));
  const onDropCard = (cardId: string, key: string) => {
    const board: Board = key === 'Commander' ? 'commander' : key === 'Maybeboard' ? 'maybe' : 'main';
    const category = board === 'main' && groupMode === 'category' && !TYPE_ORDER.includes(key) ? key : '';
    addCard(cardId, board, category);
  };
  const onNewCategory = ({ entryId, cardId }: { entryId?: number; cardId?: string }) => {
    const category = window.prompt('Name the new category (e.g. Ramp, Card draw, Wincons)')?.trim();
    if (!category) return;
    if (cardId) addCard(cardId, 'main', category);
    const entry = deck.entries.find((e) => e.id === entryId);
    if (entry) patchEntry(entry, { board: 'main', category });
  };
  const onRenameGroup = (key: string) => {
    const next = window.prompt(`Rename category “${key}” to`, key)?.trim();
    if (next && next !== key) run(api.renameCategory(deck.id, key, next));
  };
  const saveName = () => {
    if (name.trim() && name !== deck.name) run(api.patchDeck(deck.id, { name: name.trim() }));
  };
  const download = () =>
    api.exportText(deck.id).then((text) => {
      const a = document.createElement('a');
      a.href = URL.createObjectURL(new Blob([text], { type: 'text/plain' }));
      a.download = `${deck.name.replace(/[^\w-]+/g, '_')}.txt`;
      a.click();
      URL.revokeObjectURL(a.href);
    }, toast.error);
  const duplicate = () => api.duplicateDeck(deck.id).then((d) => (location.hash = `#/deck/${d.id}`), toast.error);
  const remove = () => {
    if (window.confirm(`Delete “${deck.name}”? This cannot be undone.`)) api.deleteDeck(deck.id).then(() => (location.hash = '#/'), toast.error);
  };

  const modalEntry = modalEntryId !== null ? deck.entries.find((e) => e.id === modalEntryId) : undefined;
  const commander = stats.commanders[0]?.card;
  const errors = issues.filter((i) => i.level === 'error').length;

  return (
    <div className="deck-page" ref={pageRef}>
      <header className="deck-hero" style={commander ? { ['--hero' as string]: `url(${img(commander.id, 'art_crop')})` } : undefined}>
        <div className="hero-inner">
          <div className="hero-commanders">
            {stats.commanders.map((e) => (
              <button key={e.id} className="hero-cmd" onClick={() => setModalEntryId(e.id)} title={e.name}>
                <img src={img(e.card!.id, 'normal')} alt={e.name} />
              </button>
            ))}
          </div>
          <div className="hero-text">
            <div className="hero-format">
              Commander · <Identity colors={stats.identity} size={18} />
            </div>
            <input className="hero-name" value={name} onChange={(e) => setName(e.target.value)} onBlur={saveName} onKeyDown={(e) => e.key === 'Enter' && (e.target as HTMLInputElement).blur()} aria-label="Deck name" />
            <div className="hero-commander-names">{stats.commanders.map((e) => e.name).join(' & ') || 'No commander yet'}</div>
            <div className="hero-chips">
              <span className={`chip ${stats.total === 100 ? 'chip-good' : 'chip-bad'}`}>{stats.total}/100 cards</span>
              <span className={`chip ${errors ? 'chip-bad' : 'chip-good'}`}>{errors ? `✕ ${errors} rule problem${errors > 1 ? 's' : ''}` : '✓ Legal'}</span>
              <span className="chip">{stats.lands} lands</span>
              <span className="chip">avg MV {stats.avgMv.toFixed(2)}</span>
              <span className="chip">{fmtUsd(stats.priceUsd)}</span>
              {stats.brlCards > 0 && <span className="chip">{fmtBrl(stats.priceBrl)} LGS</span>}
              <span className="chip">{stats.gameChangers.length} game changer{stats.gameChangers.length === 1 ? '' : 's'}</span>
            </div>
          </div>
          <div className="hero-actions">
            <button className="btn" onClick={() => setHandOpen(true)}>
              Sample hand
            </button>
            <button className="btn" onClick={() => setImportOpen(true)}>
              Add list
            </button>
            <button className="btn" onClick={download}>
              Export .txt
            </button>
            <button className="btn" onClick={() => setBookmarksOpen(true)} title="Shopping list as Vivaldi bookmarks, one folder per store">
              Export HTML Bookmarks
            </button>
            <button className="btn" onClick={duplicate}>
              Duplicate
            </button>
            <button className="btn btn-danger" onClick={remove}>
              Delete
            </button>
          </div>
        </div>
      </header>

      <div className="toolbar" ref={toolbarRef}>
        <button className={`btn ${showSearch === '1' ? 'btn-on' : ''}`} onClick={() => setShowSearch(showSearch === '1' ? '0' : '1')}>
          ⌕ Search
        </button>
        <Segmented<ViewMode>
          label="View"
          value={view}
          onChange={setView}
          options={[
            ['stacks', 'Stacks'],
            ['grid', 'Grid'],
            ['list', 'List'],
            ['text', 'Text'],
          ]}
        />
        <label className="tool">
          Group
          <select className="select" value={groupMode} onChange={(e) => setGroupMode(e.target.value as GroupMode)}>
            <option value="category">Category</option>
            <option value="type">Type</option>
            <option value="mv">Mana value</option>
            <option value="color">Color</option>
            <option value="role">Role</option>
          </select>
        </label>
        <label className="tool">
          Sort
          <select className="select" value={sort} onChange={(e) => setSort(e.target.value as SortMode)}>
            <option value="mv">Mana value</option>
            <option value="name">Name</option>
            <option value="price">Price</option>
            <option value="type">Type</option>
          </select>
        </label>
        {(view === 'stacks' || view === 'grid') && (
          <label className="tool">
            Size
            <input type="range" min={110} max={260} step={10} value={cardWidth} onChange={(e) => setCardWidth(e.target.value)} aria-label="Card size" />
          </label>
        )}
        <label className="check">
          <input type="checkbox" checked={showMaybe === '1'} onChange={(e) => setShowMaybe(e.target.checked ? '1' : '0')} />
          Maybeboard ({stats.maybe.reduce((s, e) => s + e.qty, 0)})
        </label>
        {highlight && (
          <button className="chip chip-btn chip-accent" onClick={() => setHighlight(null)}>
            Highlighting: {highlight.label} ✕
          </button>
        )}
        <span className="spacer" />
        <button className={`btn ${showStats === '1' ? 'btn-on' : ''}`} onClick={() => setShowStats(showStats === '1' ? '0' : '1')}>
          ▤ Stats
        </button>
      </div>

      <div className={`deck-body ${showSearch === '1' ? 'with-search' : ''} ${showStats === '1' ? 'with-stats' : ''}`}>
        {showSearch === '1' && (
          <SearchPanel
            identity={stats.commanders.length ? stats.identity : null}
            hasCommander={stats.commanders.length > 0}
            inDeck={inDeck}
            onOpen={setModalCard}
            onAdd={(card, board) => addCard(card.id, board, '', `${card.name} → ${board === 'maybe' ? 'maybeboard' : 'deck'}`)}
          />
        )}
        <main className="deck-main">
          <DeckView
            groups={groups}
            view={view}
            groupMode={groupMode}
            cardWidth={Number(cardWidth)}
            highlight={highlight?.test ?? null}
            exportText={exportText}
            onOpen={(e) => setModalEntryId(e.id)}
            onQty={onQty}
            onDropEntry={onDropEntry}
            onDropCard={onDropCard}
            onRenameGroup={onRenameGroup}
            onNewCategory={onNewCategory}
          />
        </main>
        {showStats === '1' && <StatsPanel stats={stats} issues={issues} highlight={highlight} onHighlight={setHighlight} />}
      </div>

      {modalEntry?.card && (
        <CardModal
          card={modalEntry.card}
          entry={modalEntry}
          deck={deck}
          onClose={() => setModalEntryId(null)}
          onPatch={(patch) => {
            if (patch.qty === 0) setModalEntryId(null);
            patchEntry(modalEntry, patch);
          }}
          onRemove={() => {
            setModalEntryId(null);
            patchEntry(modalEntry, { qty: 0 });
          }}
        />
      )}
      {modalCard && (
        <CardModal
          card={modalCard}
          onClose={() => setModalCard(null)}
          onAdd={(board) => {
            addCard(modalCard.id, board, '', `${modalCard.name} added`);
            setModalCard(null);
          }}
        />
      )}
      {handOpen && <SampleHand deck={deck} onClose={() => setHandOpen(false)} />}
      {importOpen && <ImportDialog deckId={deck.id} onClose={() => setImportOpen(false)} onDone={setDeck} />}
      {bookmarksOpen && <BookmarksDialog deck={deck} onClose={() => setBookmarksOpen(false)} />}
    </div>
  );
}
