import { useEffect, useState } from 'react';
import { api, img } from '../api';
import { ImportDialog, NewDeckDialog } from '../components/Dialogs';
import { Identity } from '../components/Mana';
import { fmtUsd } from '../lib/deck';
import { toast } from '../lib/events';
import type { Deck, DeckSummary, Status } from '../types';

const ago = (iso: string) => {
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 60) return 'just now';
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return new Date(iso).toLocaleDateString();
};

export function DeckListPage({ status }: { status: Status | null }) {
  const [decks, setDecks] = useState<DeckSummary[] | null>(null);
  const [newOpen, setNewOpen] = useState(false);
  const [importOpen, setImportOpen] = useState(false);
  const open = (d: Deck) => (location.hash = `#/deck/${d.id}`);

  useEffect(() => {
    api.decks().then(setDecks, toast.error);
  }, []);

  return (
    <div className="list-page">
      {status && status.cards < 1000 && (
        <div className="notice">
          The local card database is empty, so searches go to Scryfall online. <a href="#/db">Download the card database</a> (about 45 MB, under a minute) for instant search and stats.
        </div>
      )}
      <div className="list-head">
        <h1>Commander decks</h1>
        <div className="row gap">
          <button className="btn" onClick={() => setImportOpen(true)}>
            Import list / CSV
          </button>
          <button className="btn btn-primary" onClick={() => setNewOpen(true)}>
            + New deck
          </button>
        </div>
      </div>
      {decks === null ? (
        <p className="muted">Loading…</p>
      ) : decks.length === 0 ? (
        <div className="empty-deck">
          <h3>No decks yet</h3>
          <p className="muted">Start a new deck from a commander, or import a decklist or one of the workspace CSVs (EDHREC exports, budget decks).</p>
        </div>
      ) : (
        <div className="deck-tiles">
          {decks.map((d) => (
            <a key={d.id} className="deck-tile" href={`#/deck/${d.id}`}>
              <div className="deck-tile-art" style={d.cover_id ? { backgroundImage: `url(${img(d.cover_id, 'art_crop')})` } : undefined} />
              <div className="deck-tile-body">
                <div className="row between">
                  <Identity colors={d.color_identity} size={15} />
                  <span className={`chip chip-sm ${d.card_count === 100 ? 'chip-good' : ''}`}>{d.card_count}/100</span>
                </div>
                <h3>{d.name}</h3>
                <div className="muted small">{d.commanders.map((c) => c.name).join(' & ') || 'No commander'}</div>
                <div className="row between small muted">
                  <span>{fmtUsd(d.price_usd)}</span>
                  <span>{ago(d.updated_at)}</span>
                </div>
              </div>
            </a>
          ))}
        </div>
      )}
      {newOpen && <NewDeckDialog onClose={() => setNewOpen(false)} onDone={open} />}
      {importOpen && <ImportDialog onClose={() => setImportOpen(false)} onDone={open} />}
    </div>
  );
}
