import { useEffect, useState } from 'react';
import { api, img, type CardPatch } from '../api';
import { categoryNames, fmtBrl, fmtUsd, primaryType, ROLE_LABELS } from '../lib/deck';
import { toast } from '../lib/events';
import type { Board, Card, Deck, Entry, Face } from '../types';
import { CardImage, Modal, Segmented } from './Common';
import { ManaCost, OracleText } from './Mana';

const edhrecSlug = (name: string) =>
  name
    .split(' // ')[0]
    .normalize('NFKD')
    .replace(/[̀-ͯ]/g, '')
    .replace(/['’]/g, '')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-|-$/g, '');

function Stats({ f }: { f: Pick<Face, 'power' | 'toughness' | 'loyalty' | 'defense'> }) {
  if (f.power != null) return <div className="pt">{f.power}/{f.toughness}</div>;
  if (f.loyalty != null) return <div className="pt">Loyalty {f.loyalty}</div>;
  if (f.defense != null) return <div className="pt">Defense {f.defense}</div>;
  return null;
}

function CardText({ card }: { card: Card }) {
  if (card.faces.length > 1) {
    return (
      <>
        {card.faces.map((f) => (
          <section key={f.name} className="face">
            <div className="face-head">
              <strong>{f.name}</strong>
              <ManaCost cost={f.mana_cost} />
            </div>
            <div className="type-line">{f.type_line}</div>
            <OracleText text={f.oracle_text} />
            <Stats f={f} />
          </section>
        ))}
      </>
    );
  }
  return (
    <section className="face">
      <div className="type-line">{card.type_line}</div>
      <OracleText text={card.oracle_text} />
      <Stats f={card} />
    </section>
  );
}

interface Props {
  card: Card;
  entry?: Entry;
  deck?: Deck;
  onClose: () => void;
  onPatch?: (patch: CardPatch) => void;
  onRemove?: () => void;
  onAdd?: (board: Board) => void;
}

export function CardModal({ card, entry, deck, onClose, onPatch, onRemove, onAdd }: Props) {
  const [face, setFace] = useState(0);
  const [category, setCategory] = useState(entry?.category ?? '');
  const [prints, setPrints] = useState<Card[] | null>(null);
  const [loadingPrints, setLoadingPrints] = useState(false);
  useEffect(() => setCategory(entry?.category ?? ''), [entry?.category]);

  const loadPrints = () => {
    setLoadingPrints(true);
    api
      .printings(card.oracle_id)
      .then(setPrints)
      .catch(toast.error)
      .finally(() => setLoadingPrints(false));
  };
  const commitCategory = () => {
    if (entry && category.trim() !== entry.category) onPatch?.({ category: category.trim() });
  };
  const legal = card.legal_commander;

  return (
    <Modal title={card.name} onClose={onClose} wide>
      <div className="card-modal">
        <div className="card-modal-image">
          <CardImage card={card} size="large" face={face} preview={false} />
          {card.image_faces > 1 && (
            <button className="btn" onClick={() => setFace(1 - face)}>
              ⟲ Flip
            </button>
          )}
        </div>
        <div className="card-modal-info">
          <div className="face-head big">
            <strong>{card.name}</strong>
            <ManaCost cost={card.faces.length > 1 ? '' : card.mana_cost} size={20} />
          </div>
          <CardText card={card} />

          <div className="chips">
            <span className={`chip ${legal === 'legal' ? 'chip-good' : 'chip-bad'}`}>
              {legal === 'legal' ? '✓ Commander legal' : legal === 'banned' ? '⛔ Banned' : '✕ Not legal'}
            </span>
            {card.game_changer && <span className="chip chip-warn">★ Game changer</span>}
            {card.roles.map((r) => (
              <span key={r} className="chip">
                {ROLE_LABELS[r] ?? r}
              </span>
            ))}
          </div>

          <dl className="facts">
            <dt>Printing</dt>
            <dd>
              {card.set_name} ({card.set.toUpperCase()}) #{card.collector_number} · {card.rarity}
              {card.artist && <> · {card.artist}</>}
            </dd>
            <dt>Scryfall</dt>
            <dd>
              {card.prices.usd != null ? fmtUsd(card.prices.usd) : '—'}
              {card.prices.usd_foil != null && <> · foil {fmtUsd(card.prices.usd_foil)}</>}
              {card.prices.eur != null && <> · €{card.prices.eur.toFixed(2)}</>}
            </dd>
            <dt>LGS (BR)</dt>
            <dd>
              {card.lgs ? (
                <a href={card.lgs.url} target="_blank" rel="noreferrer">
                  {fmtBrl(card.lgs.price)} at {card.lgs.store}
                </a>
              ) : (
                <span className="muted">not scraped yet</span>
              )}
              {card.lgs && <span className="muted"> · checked {card.lgs.checked}</span>}
            </dd>
            {card.edhrec_rank && (
              <>
                <dt>EDHREC rank</dt>
                <dd>#{card.edhrec_rank.toLocaleString()}</dd>
              </>
            )}
          </dl>

          {entry && deck && onPatch ? (
            <div className="entry-controls">
              <div className="row">
                <label className="field-label">Copies</label>
                <div className="stepper">
                  <button onClick={() => onPatch({ qty: entry.qty - 1 })} aria-label="One fewer">−</button>
                  <span>{entry.qty}</span>
                  <button onClick={() => onPatch({ qty: entry.qty + 1 })} aria-label="One more">+</button>
                </div>
              </div>
              <div className="row">
                <label className="field-label">Board</label>
                <Segmented<Board>
                  label="Board"
                  value={entry.board}
                  onChange={(board) => onPatch({ board })}
                  options={[
                    ['commander', 'Commander'],
                    ['main', 'Deck'],
                    ['maybe', 'Maybeboard'],
                  ]}
                />
              </div>
              {entry.board === 'main' && (
                <div className="row">
                  <label className="field-label" htmlFor="cat-input">
                    Category
                  </label>
                  <input
                    id="cat-input"
                    className="input"
                    list="cat-list"
                    placeholder={`Auto (${primaryType(card)})`}
                    value={category}
                    onChange={(e) => setCategory(e.target.value)}
                    onBlur={commitCategory}
                    onKeyDown={(e) => e.key === 'Enter' && commitCategory()}
                  />
                  <datalist id="cat-list">
                    {categoryNames(deck).map((c) => (
                      <option key={c} value={c} />
                    ))}
                  </datalist>
                </div>
              )}
              <div className="row gap">
                <button className="btn" onClick={loadPrints} disabled={loadingPrints}>
                  {loadingPrints ? 'Loading printings…' : 'Change printing'}
                </button>
                <button className="btn btn-danger" onClick={onRemove}>
                  Remove from deck
                </button>
              </div>
            </div>
          ) : (
            onAdd && (
              <div className="row gap">
                <button className="btn btn-primary" onClick={() => onAdd('main')}>
                  + Add to deck
                </button>
                <button className="btn" onClick={() => onAdd('maybe')}>
                  + Maybeboard
                </button>
                <button className="btn" onClick={() => onAdd('commander')}>
                  Set as commander
                </button>
              </div>
            )
          )}

          <div className="row gap links">
            {card.scryfall_uri && (
              <a href={card.scryfall_uri} target="_blank" rel="noreferrer">
                Scryfall ↗
              </a>
            )}
            <a href={`https://edhrec.com/cards/${edhrecSlug(card.name)}`} target="_blank" rel="noreferrer">
              EDHREC ↗
            </a>
          </div>
        </div>
      </div>

      {prints && (
        <section className="printings">
          <h3>{prints.length} printings</h3>
          <div className="printing-grid">
            {prints.map((p) => (
              <button
                key={p.id}
                className={`printing ${p.id === card.id ? 'current' : ''}`}
                onClick={() => onPatch?.({ card_id: p.id })}
                title={`${p.set_name} #${p.collector_number}`}
              >
                <img src={img(p.id, 'small')} alt={`${p.set_name} printing`} loading="lazy" />
                <span>
                  {p.set.toUpperCase()} #{p.collector_number}
                </span>
                <span className="muted">{p.prices.usd != null ? fmtUsd(p.prices.usd) : '—'}</span>
              </button>
            ))}
          </div>
        </section>
      )}
    </Modal>
  );
}
