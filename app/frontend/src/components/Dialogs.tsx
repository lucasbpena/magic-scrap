import { useEffect, useState } from 'react';
import { api, bookmarkUrl, type BookmarkOptions, type BookmarkSummary } from '../api';
import { fmtBrl, isLand, shuffledLibrary } from '../lib/deck';
import { toast } from '../lib/events';
import type { Card, Deck } from '../types';
import { CardImage, Modal, Segmented, useDebounced } from './Common';
import { Identity, ManaCost } from './Mana';

/** Draw sample opening hands from the 99 (commander stays in the command zone). */
export function SampleHand({ deck, onClose }: { deck: Deck; onClose: () => void }) {
  const [library, setLibrary] = useState<Card[]>(() => shuffledLibrary(deck));
  const [drawn, setDrawn] = useState(7);
  const [mulligans, setMulligans] = useState(0);
  const hand = library.slice(0, drawn);
  const lands = hand.filter(isLand).length;

  const newHand = (mull: number) => {
    setLibrary(shuffledLibrary(deck));
    setDrawn(7);
    setMulligans(mull);
  };

  return (
    <Modal title="Sample hand" onClose={onClose} wide>
      <div className="row gap hand-controls">
        <button className="btn btn-primary" onClick={() => newHand(0)}>
          New hand
        </button>
        <button className="btn" onClick={() => newHand(mulligans + 1)} disabled={mulligans >= 6}>
          Mulligan
        </button>
        <button className="btn" onClick={() => setDrawn(Math.min(library.length, drawn + 1))} disabled={drawn >= library.length}>
          Draw a card
        </button>
        <span className="muted">
          {drawn > 7 ? `${drawn - 7} drawn · ` : ''}
          {lands} land{lands === 1 ? '' : 's'} in {hand.length} cards
          {mulligans > 0 &&
            ` · Mulligan ${mulligans}: put ${mulligans === 1 ? 'one card' : `${mulligans} cards`} on the bottom (the first one is free in multiplayer)`}
        </span>
      </div>
      <div className="hand">
        {hand.map((card, i) => (
          <div key={`${card.id}-${i}`} className={`hand-card ${i >= 7 ? 'drawn' : ''}`}>
            <CardImage card={card} />
          </div>
        ))}
      </div>
    </Modal>
  );
}

type ImportMode = 'text' | 'csv';

/** Import a pasted decklist or a workspace CSV, as a new deck or into `deckId`. */
export function ImportDialog({ deckId, onClose, onDone }: { deckId?: number; onClose: () => void; onDone: (deck: Deck) => void }) {
  const [mode, setMode] = useState<ImportMode>('text');
  const [name, setName] = useState('');
  const [text, setText] = useState('');
  const [csvs, setCsvs] = useState<{ path: string; rows: number; cards: number }[]>([]);
  const [csvPath, setCsvPath] = useState('');
  const [busy, setBusy] = useState(false);
  const [missing, setMissing] = useState<string[] | null>(null);

  useEffect(() => {
    api.csvs().then((list) => {
      setCsvs(list);
      if (list.length) setCsvPath(list[0].path);
    }, toast.error);
  }, []);

  const submit = () => {
    setBusy(true);
    setMissing(null);
    api
      .importDeck({ name: name || undefined, deck_id: deckId, ...(mode === 'text' ? { text } : { csv_path: csvPath }) })
      .then((res) => {
        if (res.missing.length) {
          setMissing(res.missing);
          toast.info(`Imported, ${res.missing.length} card${res.missing.length > 1 ? 's' : ''} not found`);
        }
        onDone(res.deck);
        if (!res.missing.length) onClose();
      })
      .catch(toast.error)
      .finally(() => setBusy(false));
  };

  return (
    <Modal title={deckId ? 'Add cards from a list' : 'Import a deck'} onClose={onClose}>
      <div className="form">
        <Segmented<ImportMode>
          label="Source"
          value={mode}
          onChange={setMode}
          options={[
            ['text', 'Paste a list'],
            ['csv', 'Workspace CSV'],
          ]}
        />
        {!deckId && (
          <label className="field">
            <span className="field-label">Deck name</span>
            <input className="input" value={name} onChange={(e) => setName(e.target.value)} placeholder={mode === 'csv' ? 'CSV file name' : 'Imported deck'} />
          </label>
        )}
        {mode === 'text' ? (
          <label className="field">
            <span className="field-label">Decklist</span>
            <textarea
              className="input textarea"
              rows={14}
              value={text}
              onChange={(e) => setText(e.target.value)}
              placeholder={'// Commander\n1 Sidar Jabari of Zhalfir\n\n// Ramp\n1x Sol Ring (C21) 263\n1 Arcane Signet [Ramp]\n\n// Deck\n30 Plains\n\nOne card per line. Set codes, [Categories] and // section headers (Commander, Maybeboard, any category) are understood.'}
            />
          </label>
        ) : (
          <label className="field">
            <span className="field-label">CSV with a name column (counts from count/copies; Commander from sections/source)</span>
            <select className="select" value={csvPath} onChange={(e) => setCsvPath(e.target.value)}>
              {csvs.map((c) => (
                <option key={c.path} value={c.path}>
                  {c.path} — {c.cards} cards
                </option>
              ))}
            </select>
          </label>
        )}
        {missing && (
          <div className="issue issue-warning">
            <span className="issue-icon">!</span>
            <div>
              <strong>Not found on Scryfall</strong>
              <div className="issue-cards">{missing.join(' · ')}</div>
            </div>
          </div>
        )}
        <div className="row gap end">
          <button className="btn" onClick={onClose}>
            {missing ? 'Close' : 'Cancel'}
          </button>
          <button className="btn btn-primary" onClick={submit} disabled={busy || (mode === 'text' ? !text.trim() : !csvPath)}>
            {busy ? 'Importing… (unknown cards are fetched from Scryfall)' : 'Import'}
          </button>
        </div>
      </div>
    </Modal>
  );
}

/** Name a new deck and pick its commander. */
export function NewDeckDialog({ onClose, onDone }: { onClose: () => void; onDone: (deck: Deck) => void }) {
  const [name, setName] = useState('');
  const [q, setQ] = useState('');
  const [results, setResults] = useState<Card[]>([]);
  const [chosen, setChosen] = useState<Card | null>(null);
  const [busy, setBusy] = useState(false);
  const dq = useDebounced(q, 250);

  useEffect(() => {
    if (!dq.trim()) {
      setResults([]);
      return;
    }
    let live = true;
    api
      .search({ q: `${dq} is:commander`, identity: null, legal: true, online: false, order: 'edhrec', page: 1 })
      .then((r) => live && setResults(r.cards.slice(0, 24)), toast.error);
    return () => {
      live = false;
    };
  }, [dq]);

  const create = () => {
    setBusy(true);
    api
      .createDeck({ name: name.trim() || (chosen ? chosen.name.split(',')[0] : 'Untitled deck'), commander_id: chosen?.id })
      .then(onDone)
      .catch(toast.error)
      .finally(() => setBusy(false));
  };

  return (
    <Modal title="New Commander deck" onClose={onClose} wide>
      <div className="form">
        <label className="field">
          <span className="field-label">Deck name</span>
          <input className="input" value={name} onChange={(e) => setName(e.target.value)} placeholder={chosen ? chosen.name.split(',')[0] : 'Untitled deck'} />
        </label>
        <label className="field">
          <span className="field-label">Commander (optional — you can set it later)</span>
          <input className="input" type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search legendary creatures…" autoFocus />
        </label>
        <div className="commander-results">
          {results.map((c) => (
            <button key={c.id} className={`commander-pick ${chosen?.id === c.id ? 'chosen' : ''}`} onClick={() => setChosen(chosen?.id === c.id ? null : c)}>
              <CardImage card={c} size="normal" />
              <span className="row gap-sm">
                <Identity colors={c.color_identity} size={13} />
                <ManaCost cost={c.mana_cost} size={13} />
              </span>
            </button>
          ))}
        </div>
        <div className="row gap end">
          {chosen && <span className="muted">Commander: {chosen.name}</span>}
          <button className="btn" onClick={onClose}>
            Cancel
          </button>
          <button className="btn btn-primary" onClick={create} disabled={busy}>
            Create deck
          </button>
        </div>
      </div>
    </Modal>
  );
}

/** Download the deck's shopping list as Vivaldi bookmarks, one folder per store. */
export function BookmarksDialog({ deck, onClose }: { deck: Deck; onClose: () => void }) {
  const [opts, setOpts] = useState<BookmarkOptions>({ maybe: false, scryfall: true, folder: '' });
  const [summary, setSummary] = useState<BookmarkSummary | null>(null);
  const hasMaybe = deck.entries.some((e) => e.board === 'maybe');

  useEffect(() => {
    let live = true;
    const t = setTimeout(() => api.bookmarkSummary(deck.id, opts).then((s) => live && setSummary(s), toast.error), 200);
    return () => {
      live = false;
      clearTimeout(t);
    };
  }, [deck.id, opts]);

  const links = summary?.folders.reduce((n, f) => n + f.links, 0) ?? 0;
  return (
    <Modal title="Vivaldi bookmarks" onClose={onClose}>
      <div className="form">
        <p className="muted small">
          One bookmark per card, linking to its cheapest in-stock listing from the Stage 04 scrape, in one folder per store and ranked by
          price with the running total. Basic lands are left out.
        </p>
        <label className="field">
          <span className="field-label">Folder name</span>
          <input className="input" value={opts.folder} placeholder={summary?.folder ?? deck.name} onChange={(e) => setOpts({ ...opts, folder: e.target.value })} />
        </label>
        <div className="row gap">
          <label className="check">
            <input type="checkbox" checked={opts.scryfall} onChange={(e) => setOpts({ ...opts, scryfall: e.target.checked })} />
            Add cards no shop has in stock (Scryfall links)
          </label>
          {hasMaybe && (
            <label className="check">
              <input type="checkbox" checked={opts.maybe} onChange={(e) => setOpts({ ...opts, maybe: e.target.checked })} />
              Include the maybeboard
            </label>
          )}
        </div>
        {summary && (
          <table className="mini-table">
            <tbody>
              {summary.folders.map((f) => (
                <tr key={f.name}>
                  <td>{f.name}</td>
                  <td className="num">{f.links} link{f.links === 1 ? '' : 's'}</td>
                  <td className="num">{f.total ? fmtBrl(f.total) : ''}</td>
                </tr>
              ))}
              <tr>
                <td>
                  <strong>Total</strong>
                </td>
                <td className="num">
                  <strong>{links} link{links === 1 ? '' : 's'}</strong>
                </td>
                <td className="num">
                  <strong>{fmtBrl(summary.total)}</strong>
                </td>
              </tr>
            </tbody>
          </table>
        )}
        <div className="bookmark-formats">
          <a className="btn btn-primary" href={bookmarkUrl(deck.id, 'html', opts)} download>
            Download .html
          </a>
          <span className="muted small">
            In Vivaldi: menu › File › Import from Applications or Files › “Bookmarks HTML file”. Adds the folder next to your bookmarks.
          </span>
          <a className="btn" href={bookmarkUrl(deck.id, 'json', opts)} download>
            Download .json
          </a>
          <span className="muted small">
            A whole profile <code>Bookmarks</code> file: it replaces all your bookmarks. Only to use with Vivaldi closed, after backing up{' '}
            <code>~/.config/vivaldi/Default/Bookmarks</code>.
          </span>
        </div>
      </div>
    </Modal>
  );
}

