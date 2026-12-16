import { useState, type DragEvent, type ReactNode } from 'react';
import { fmtBrl, fmtUsd, priceUsd, ROLE_LABELS, TYPE_ORDER, type Group, type GroupMode } from '../lib/deck';
import { hover, toast } from '../lib/events';
import type { Entry } from '../types';
import { CardImage } from './Common';
import { ManaCost } from './Mana';
import { DRAG_CARD, DRAG_ENTRY } from './SearchPanel';

export type ViewMode = 'stacks' | 'grid' | 'list' | 'text';

interface Props {
  groups: Group[];
  view: ViewMode;
  groupMode: GroupMode;
  cardWidth: number;
  highlight: ((e: Entry) => boolean) | null;
  exportText: string;
  onOpen: (e: Entry) => void;
  onQty: (e: Entry, qty: number) => void;
  onDropEntry: (entryId: number, groupKey: string) => void;
  onDropCard: (cardId: string, groupKey: string) => void;
  onRenameGroup: (key: string) => void;
  onNewCategory: (dropped: { entryId?: number; cardId?: string }) => void;
}

const SPECIAL = new Set(['Commander', 'Maybeboard', ...TYPE_ORDER]);

function useDrop(onEntry: (id: number) => void, onCard: (id: string) => void) {
  const [over, setOver] = useState(false);
  const accepts = (e: DragEvent) => e.dataTransfer.types.includes(DRAG_ENTRY) || e.dataTransfer.types.includes(DRAG_CARD);
  return {
    over,
    props: {
      onDragOver: (e: DragEvent) => {
        if (!accepts(e)) return;
        e.preventDefault();
        e.dataTransfer.dropEffect = e.dataTransfer.types.includes(DRAG_CARD) ? 'copy' : 'move';
        if (!over) setOver(true);
      },
      onDragLeave: (e: DragEvent) => {
        if (!(e.currentTarget as Node).contains(e.relatedTarget as Node)) setOver(false);
      },
      onDrop: (e: DragEvent) => {
        e.preventDefault();
        setOver(false);
        const entry = e.dataTransfer.getData(DRAG_ENTRY);
        const card = e.dataTransfer.getData(DRAG_CARD);
        if (entry) onEntry(Number(entry));
        else if (card) onCard(card);
      },
    },
  };
}

function GroupHeader({ group, canRename, onRename }: { group: Group; canRename: boolean; onRename: () => void }) {
  return (
    <header className="group-head">
      <span className="group-name">{group.label}</span>
      <span className="group-count">{group.count}</span>
      {group.price > 0 && <span className="group-price">{fmtUsd(group.price)}</span>}
      {canRename && (
        <button className="icon-btn icon-btn-sm" onClick={onRename} title="Rename category" aria-label={`Rename ${group.label}`}>
          ✎
        </button>
      )}
    </header>
  );
}

function GroupZone({ group, props, children, className }: { group: Group; props: Props; children: ReactNode; className: string }) {
  const { over, props: dropProps } = useDrop(
    (id) => props.onDropEntry(id, group.key),
    (id) => props.onDropCard(id, group.key),
  );
  const canRename = props.groupMode === 'category' && !SPECIAL.has(group.key);
  return (
    <section className={`${className} ${over ? 'drop-over' : ''}`} {...dropProps}>
      <GroupHeader group={group} canRename={canRename} onRename={() => props.onRenameGroup(group.key)} />
      {children}
    </section>
  );
}

function NewCategoryZone({ props, className }: { props: Props; className: string }) {
  const { over, props: dropProps } = useDrop(
    (entryId) => props.onNewCategory({ entryId }),
    (cardId) => props.onNewCategory({ cardId }),
  );
  return (
    <section className={`${className} new-category ${over ? 'drop-over' : ''}`} {...dropProps}>
      <span>Drop a card here to start a new category</span>
    </section>
  );
}

function startDrag(e: DragEvent, entry: Entry) {
  e.dataTransfer.setData(DRAG_ENTRY, String(entry.id));
  e.dataTransfer.effectAllowed = 'move';
  hover.hide();
}

function CardActions({ entry, onQty }: { entry: Entry; onQty: Props['onQty'] }) {
  return (
    <div className="card-actions">
      <button onClick={() => onQty(entry, entry.qty - 1)} aria-label={`Remove one ${entry.name}`}>
        −
      </button>
      <button onClick={() => onQty(entry, entry.qty + 1)} aria-label={`Add one ${entry.name}`}>
        +
      </button>
    </div>
  );
}

function Stacks(props: Props) {
  const w = props.cardWidth;
  const h = Math.round(w * 1.396);
  const offset = Math.round(w * 0.152);
  return (
    <div className="stacks" style={{ ['--card-w' as string]: `${w}px` }}>
      {props.groups.map((g) => (
        <GroupZone key={g.key} group={g} props={props} className="stack-col">
          <div className="stack" style={{ height: offset * Math.max(0, g.entries.length - 1) + h }}>
            {g.entries.map((e, i) => (
              <div
                key={e.id}
                className={`stack-card ${props.highlight && !props.highlight(e) ? 'dim' : ''}`}
                style={{ top: i * offset, zIndex: i }}
                draggable
                onDragStart={(ev) => startDrag(ev, e)}
              >
                <CardImage card={e.card!} onClick={() => props.onOpen(e)} />
                {e.qty > 1 && <span className="qty-badge">×{e.qty}</span>}
                <CardActions entry={e} onQty={props.onQty} />
              </div>
            ))}
          </div>
        </GroupZone>
      ))}
      {props.groupMode === 'category' && <NewCategoryZone props={props} className="stack-col" />}
    </div>
  );
}

function Grid(props: Props) {
  return (
    <div className="grid-view" style={{ ['--card-w' as string]: `${props.cardWidth}px` }}>
      {props.groups.map((g) => (
        <GroupZone key={g.key} group={g} props={props} className="grid-group">
          <div className="grid-cards">
            {g.entries.map((e) => (
              <div
                key={e.id}
                className={`grid-card ${props.highlight && !props.highlight(e) ? 'dim' : ''}`}
                draggable
                onDragStart={(ev) => startDrag(ev, e)}
              >
                <CardImage card={e.card!} onClick={() => props.onOpen(e)} />
                {e.qty > 1 && <span className="qty-badge">×{e.qty}</span>}
                <CardActions entry={e} onQty={props.onQty} />
              </div>
            ))}
          </div>
        </GroupZone>
      ))}
      {props.groupMode === 'category' && <NewCategoryZone props={props} className="grid-group" />}
    </div>
  );
}

function List(props: Props) {
  return (
    <div className="list-view">
      {props.groups.map((g) => (
        <GroupZone key={g.key} group={g} props={props} className="list-group">
          <table className="card-table">
            <tbody>
              {g.entries.map((e) => {
                const c = e.card!;
                const usd = priceUsd(c);
                return (
                  <tr
                    key={e.id}
                    className={props.highlight && !props.highlight(e) ? 'dim' : ''}
                    draggable
                    onDragStart={(ev) => startDrag(ev, e)}
                  >
                    <td className="qty-cell">
                      <div className="stepper stepper-sm">
                        <button onClick={() => props.onQty(e, e.qty - 1)} aria-label={`Remove one ${e.name}`}>
                          −
                        </button>
                        <span>{e.qty}</span>
                        <button onClick={() => props.onQty(e, e.qty + 1)} aria-label={`Add one ${e.name}`}>
                          +
                        </button>
                      </div>
                    </td>
                    <td className="name-cell">
                      <button className="link-btn" onClick={() => props.onOpen(e)} onMouseEnter={() => hover.show(c)} onMouseLeave={hover.hide}>
                        {e.name}
                      </button>
                      {c.game_changer && <span className="gc-dot" title="Game changer">★</span>}
                    </td>
                    <td className="cost-cell">
                      <ManaCost cost={c.mana_cost} size={14} />
                    </td>
                    <td className="type-cell muted">{c.type_line}</td>
                    <td className="role-cell">
                      {c.roles.slice(0, 2).map((r) => (
                        <span key={r} className="chip chip-sm">
                          {ROLE_LABELS[r]}
                        </span>
                      ))}
                    </td>
                    <td className="num">{usd != null ? fmtUsd(usd * e.qty) : '—'}</td>
                    <td className="num muted">{c.lgs ? fmtBrl(c.lgs.price * e.qty) : ''}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </GroupZone>
      ))}
    </div>
  );
}

function TextExport({ text }: { text: string }) {
  return (
    <div className="text-view">
      <div className="row gap">
        <button
          className="btn"
          onClick={() =>
            navigator.clipboard.writeText(text).then(
              () => toast.info('Decklist copied'),
              () => toast.error('Clipboard not available'),
            )
          }
        >
          Copy list
        </button>
        <span className="muted">Import-ready text: works here, in Archidekt, Moxfield and most deck tools.</span>
      </div>
      <pre>{text}</pre>
    </div>
  );
}

export function DeckView(props: Props) {
  if (props.view === 'text') return <TextExport text={props.exportText} />;
  if (!props.groups.length) {
    return (
      <div className="empty-deck">
        <h3>This deck is empty</h3>
        <p className="muted">Search on the left and click “+ Deck”, drag cards in, or import a list.</p>
      </div>
    );
  }
  if (props.view === 'grid') return <Grid {...props} />;
  if (props.view === 'list') return <List {...props} />;
  return <Stacks {...props} />;
}
