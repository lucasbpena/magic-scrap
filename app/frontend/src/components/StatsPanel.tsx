import { useState, type ReactNode } from 'react';
import {
  atLeast,
  COLOR_NAMES,
  fmtBrl,
  fmtUsd,
  hyper,
  isCreature,
  isLand,
  manaCost,
  mvBucket,
  pct,
  pips,
  primaryType,
  priceUsd,
  ROLE_LABELS,
  ROLE_ORDER,
  ROLE_TARGETS,
  type CurvePoint,
  type DeckStats,
  type Issue,
} from '../lib/deck';
import { hover } from '../lib/events';
import type { Entry } from '../types';
import { Sym } from './Mana';

export interface Highlight {
  label: string;
  test: (e: Entry) => boolean;
}

interface Props {
  stats: DeckStats;
  issues: Issue[];
  highlight: Highlight | null;
  onHighlight: (h: Highlight | null) => void;
}

const W = 320;

function barPath(x: number, y: number, w: number, h: number, r: number) {
  const rr = Math.max(0, Math.min(r, h, w / 2));
  return `M${x},${y + h}V${y + rr}Q${x},${y} ${x + rr},${y}H${x + w - rr}Q${x + w},${y} ${x + w},${y + rr}V${y + h}Z`;
}

function niceMax(v: number) {
  if (v <= 4) return 4;
  const step = v <= 10 ? 2 : v <= 25 ? 5 : 10;
  return Math.ceil(v / step) * step;
}

interface ColumnDatum {
  label: string;
  segments: number[]; // stacked bottom -> top, one per series
  tooltip: ReactNode;
  active?: boolean;
  capLabel?: string;
}

/** Column chart (optionally stacked) with hover tooltips and a click handler per column. */
function ColumnChart({ data, series, onSelect, height = 170, yFormat = (v: number) => String(v) }: {
  data: ColumnDatum[];
  series: string[]; // CSS colors
  onSelect?: (i: number) => void;
  height?: number;
  yFormat?: (v: number) => string;
}) {
  const [hovered, setHovered] = useState<number | null>(null);
  const m = { top: 18, right: 4, bottom: 22, left: 28 };
  const plotW = W - m.left - m.right;
  const plotH = height - m.top - m.bottom;
  const max = niceMax(Math.max(1, ...data.map((d) => d.segments.reduce((a, b) => a + b, 0))));
  const ticks = [0, max / 2, max];
  const band = plotW / data.length;
  const barW = Math.min(24, band * 0.62);
  const y = (v: number) => m.top + plotH - (v / max) * plotH;

  return (
    <div className="chart">
      <svg viewBox={`0 0 ${W} ${height}`} role="img" aria-label="Column chart">
        {ticks.map((t) => (
          <g key={t}>
            <line x1={m.left} x2={W - m.right} y1={y(t)} y2={y(t)} className={t === 0 ? 'axis' : 'gridline'} />
            <text x={m.left - 6} y={y(t)} className="tick" textAnchor="end" dominantBaseline="middle">
              {yFormat(t)}
            </text>
          </g>
        ))}
        {data.map((d, i) => {
          const cx = m.left + band * i + band / 2;
          const x = cx - barW / 2;
          const total = d.segments.reduce((a, b) => a + b, 0);
          const visible = d.segments.map((v, s) => [v, s] as const).filter(([v]) => v > 0);
          let acc = 0;
          return (
            <g key={d.label} className={`col ${d.active ? 'active' : ''} ${hovered === i ? 'hover' : ''}`}>
              {visible.map(([v, s], k) => {
                const top = k === visible.length - 1;
                const y0 = y(acc + v);
                const hgt = y(acc) - y(acc + v) - (k > 0 ? 2 : 0); // 2px surface gap between segments
                acc += v;
                return <path key={s} d={top ? barPath(x, y0, barW, Math.max(hgt, 1), 4) : `M${x},${y0}h${barW}v${Math.max(hgt, 1)}h${-barW}Z`} fill={series[s]} />;
              })}
              {total > 0 && (
                <text x={cx} y={y(total) - 5} className="cap" textAnchor="middle">
                  {d.capLabel ?? total}
                </text>
              )}
              <text x={cx} y={height - 6} className="tick" textAnchor="middle">
                {d.label}
              </text>
              <rect
                x={m.left + band * i}
                y={m.top - 14}
                width={band}
                height={plotH + 14 + m.bottom}
                fill="transparent"
                className="hit"
                onMouseEnter={() => setHovered(i)}
                onMouseLeave={() => setHovered(null)}
                onClick={() => onSelect?.(i)}
                tabIndex={onSelect ? 0 : -1}
                onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && onSelect?.(i)}
                aria-label={d.label}
              />
            </g>
          );
        })}
      </svg>
      {hovered !== null && (
        <div
          className="chart-tip"
          style={{ left: `${((m.left + band * hovered + band / 2) / W) * 100}%`, top: `${(y(data[hovered].segments.reduce((a, b) => a + b, 0)) / height) * 100}%` }}
        >
          {data[hovered].tooltip}
        </div>
      )}
    </div>
  );
}

function Legend({ items }: { items: [string, string][] }) {
  return (
    <div className="legend">
      {items.map(([color, label]) => (
        <span key={label}>
          <i className="swatch" style={{ background: color }} />
          {label}
        </span>
      ))}
    </div>
  );
}

function Tile({ label, value, sub, tone }: { label: string; value: string; sub?: string; tone?: 'good' | 'bad' }) {
  return (
    <div className={`tile ${tone ? `tile-${tone}` : ''}`}>
      <div className="tile-label">{label}</div>
      <div className="tile-value">{value}</div>
      {sub && <div className="tile-sub">{sub}</div>}
    </div>
  );
}

function CurveSection({ stats, highlight, onHighlight }: Omit<Props, 'issues'>) {
  const data: ColumnDatum[] = stats.curve.map((p: CurvePoint) => ({
    label: p.label,
    segments: [p.creature, p.other],
    active: highlight?.label === `Mana value ${p.label}`,
    tooltip: (
      <>
        <strong>
          MV {p.label}: {p.creature + p.other} cards
        </strong>
        <div className="muted">
          {p.creature} creatures · {p.other} other
        </div>
        <div className="tip-names">{p.names.slice(0, 10).join(', ')}{p.names.length > 10 ? ` +${p.names.length - 10}` : ''}</div>
      </>
    ),
  }));
  const select = (i: number) => {
    const label = `Mana value ${stats.curve[i].label}`;
    onHighlight(highlight?.label === label ? null : { label, test: (e) => !!e.card && !isLand(e.card) && mvBucket(e.card) === i });
  };
  return (
    <section className="stat-section">
      <h3>Mana curve</h3>
      <Legend items={[['var(--series-1)', 'Creatures'], ['var(--series-2)', 'Non-creature spells']]} />
      <ColumnChart data={data} series={['var(--series-1)', 'var(--series-2)']} onSelect={select} />
      <p className="stat-note">
        Average mana value <strong>{stats.avgMv.toFixed(2)}</strong> over {stats.nonlands} non-land cards. Click a column to highlight it.
      </p>
    </section>
  );
}

function ColorSection({ stats, highlight, onHighlight }: Omit<Props, 'issues'>) {
  const totalPips = Object.values(stats.pips).reduce((a, b) => a + b, 0);
  const colors = [...stats.identity, ...(stats.pips.C > 0 ? ['C'] : [])];
  if (!colors.length) return null;
  return (
    <section className="stat-section">
      <h3>Color balance</h3>
      <Legend items={[['var(--series-1)', 'Share of mana symbols'], ['var(--series-2)', 'Share of lands making it']]} />
      <div className="color-rows">
        {colors.map((c) => {
          const pipShare = totalPips ? stats.pips[c] / totalPips : 0;
          const landShare = stats.lands ? stats.landSources[c] / stats.lands : 0;
          const label = `${COLOR_NAMES[c]} mana`;
          const low = c !== 'C' && pipShare > 0 && landShare + 0.1 < pipShare;
          return (
            <button
              key={c}
              className={`color-row ${highlight?.label === label ? 'active' : ''}`}
              onClick={() => onHighlight(highlight?.label === label ? null : { label, test: (e) => !!e.card && (pips(manaCost(e.card))[c] > 0 || (isLand(e.card) && e.card.produced_mana.includes(c))) })}
            >
              <Sym s={`{${c}}`} size={20} />
              <div className="color-bars">
                <div className="bar-line">
                  <div className="bar" style={{ width: pct(pipShare), background: 'var(--series-1)' }} />
                  <span>
                    {pct(pipShare)} · {Math.round(stats.pips[c] * 10) / 10} symbols
                  </span>
                </div>
                <div className="bar-line">
                  <div className="bar" style={{ width: pct(landShare), background: 'var(--series-2)' }} />
                  <span>
                    {pct(landShare)} · {stats.landSources[c]} lands
                    {stats.rockSources[c] > 0 && ` + ${stats.rockSources[c]} ramp`}
                  </span>
                </div>
              </div>
              {low && (
                <span className="status status-warn" title="Fewer sources than this color's share of mana symbols">
                  ! low
                </span>
              )}
            </button>
          );
        })}
      </div>
    </section>
  );
}

function TypeSection({ stats, highlight, onHighlight }: Omit<Props, 'issues'>) {
  const max = Math.max(1, ...stats.types.map((t) => t.count));
  return (
    <section className="stat-section">
      <h3>Card types</h3>
      <div className="hbars">
        {stats.types.map((t) => {
          const label = `Type ${t.type}`;
          return (
            <button
              key={t.type}
              className={`hbar-row ${highlight?.label === label ? 'active' : ''}`}
              onClick={() => onHighlight(highlight?.label === label ? null : { label, test: (e) => !!e.card && primaryType(e.card) === t.type })}
            >
              <span className="hbar-label">{t.type}</span>
              <span className="hbar-track">
                <span className="hbar" style={{ width: `${(t.count / max) * 100}%` }} />
              </span>
              <span className="hbar-value">{t.count}</span>
            </button>
          );
        })}
      </div>
      {stats.mdfcLands > 0 && <p className="stat-note">Plus {stats.mdfcLands} spell // land double-faced cards counted as spells.</p>}
    </section>
  );
}

function RoleSection({ stats, highlight, onHighlight }: Omit<Props, 'issues'>) {
  const max = Math.max(12, ...Object.values(stats.roles));
  return (
    <section className="stat-section">
      <h3>Deck roles</h3>
      <div className="hbars">
        {ROLE_ORDER.map((r) => {
          const count = stats.roles[r];
          const target = ROLE_TARGETS[r];
          const label = `Role ${ROLE_LABELS[r]}`;
          const ok = target === undefined || count >= target;
          return (
            <button
              key={r}
              className={`hbar-row ${highlight?.label === label ? 'active' : ''}`}
              onClick={() => onHighlight(highlight?.label === label ? null : { label, test: (e) => !!e.card && !isLand(e.card) && e.card.roles.includes(r) })}
            >
              <span className="hbar-label">{ROLE_LABELS[r]}</span>
              <span className="hbar-track">
                <span className={`hbar ${target !== undefined ? (ok ? 'hbar-good' : 'hbar-warn') : ''}`} style={{ width: `${(count / max) * 100}%` }} />
                {target !== undefined && <span className="hbar-target" style={{ left: `${(target / max) * 100}%` }} title={`Target ${target}`} />}
              </span>
              <span className="hbar-value">
                {count}
                {target !== undefined && <span className="muted">/{target}</span>}
                {target !== undefined && <span className={ok ? 'ok-mark' : 'warn-mark'}>{ok ? ' ✓' : ' !'}</span>}
              </span>
            </button>
          );
        })}
      </div>
      <p className="stat-note">From Scryfall Tagger oracle tags. Marks show a common Commander template (10 ramp, 10 draw, 8 removal, 2 wipes).</p>
    </section>
  );
}

function HandSection({ stats }: { stats: DeckStats }) {
  const N = stats.library;
  const K = stats.main.filter((e) => isLand(e.card!)).reduce((s, e) => s + e.qty, 0);
  if (N < 8) return null;
  const dist = Array.from({ length: 8 }, (_, k) => hyper(N, K, 7, k));
  const keep = dist.slice(2, 5).reduce((a, b) => a + b, 0);
  const ramp = stats.main.filter((e) => !isLand(e.card!) && e.card!.roles.includes('ramp')).reduce((s, e) => s + e.qty, 0);
  const cmd = stats.commanders[0]?.card;
  const cmdMv = cmd ? Math.max(1, Math.round(cmd.cmc)) : 0;
  const data: ColumnDatum[] = dist.map((p, k) => ({
    label: String(k),
    segments: [p * 100],
    capLabel: p >= 0.05 ? `${Math.round(p * 100)}` : '',
    tooltip: (
      <>
        <strong>
          {k} land{k === 1 ? '' : 's'}: {(p * 100).toFixed(1)}%
        </strong>
        <div className="muted">in an opening hand of 7</div>
      </>
    ),
  }));
  return (
    <section className="stat-section">
      <h3>Opening hand</h3>
      <p className="stat-note">Chance of each land count in 7 cards ({K} lands in {N}).</p>
      <ColumnChart data={data} series={['var(--series-1)']} height={150} yFormat={(v) => `${v}%`} />
      <ul className="odds">
        <li>
          <strong>{pct(keep)}</strong> to open with 2–4 lands
        </li>
        {ramp > 0 && (
          <li>
            <strong>{pct(atLeast(N, ramp, 7, 1))}</strong> to open with a ramp piece ({ramp} in deck)
          </li>
        )}
        {cmd && cmdMv > 1 && (
          <li>
            <strong>{pct(atLeast(N, K, 7 + cmdMv - 1, cmdMv))}</strong> on the play / <strong>{pct(atLeast(N, K, 7 + cmdMv, cmdMv))}</strong> on the draw to hit {cmdMv} lands by turn {cmdMv} for {cmd.name.split(',')[0]}
          </li>
        )}
      </ul>
    </section>
  );
}

function PriceSection({ stats }: { stats: DeckStats }) {
  return (
    <section className="stat-section">
      <h3>Most expensive</h3>
      <table className="mini-table">
        <tbody>
          {stats.priciest.map((e) => (
            <tr key={e.id}>
              <td>
                <span className="link-btn" onMouseEnter={() => hover.show(e.card!)} onMouseLeave={hover.hide}>
                  {e.name}
                </span>
              </td>
              <td className="num">{fmtUsd(priceUsd(e.card!)! * e.qty)}</td>
              <td className="num muted">
                {e.card!.lgs ? (
                  <a href={e.card!.lgs.url} target="_blank" rel="noreferrer">
                    {fmtBrl(e.card!.lgs.price * e.qty)}
                  </a>
                ) : (
                  ''
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

function IssueSection({ issues }: { issues: Issue[] }) {
  const icon = { error: '✕', warning: '!', info: 'i' };
  return (
    <section className="stat-section">
      <h3>Commander checks</h3>
      <ul className="issues">
        {issues.map((it) => (
          <li key={it.title} className={`issue issue-${it.level}`}>
            <span className="issue-icon" aria-label={it.level}>
              {icon[it.level]}
            </span>
            <div>
              <strong>{it.title}</strong>
              {it.detail && <div className="muted">{it.detail}</div>}
              {it.cards && it.cards.length > 0 && <div className="issue-cards">{it.cards.join(' · ')}</div>}
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}

export function StatsPanel(props: Props) {
  const { stats, issues } = props;
  const errors = issues.filter((i) => i.level === 'error').length;
  const creatures = stats.main.concat(stats.commanders).filter((e) => isCreature(e.card!)).reduce((s, e) => s + e.qty, 0);
  return (
    <aside className="stats-panel" aria-label="Deck statistics">
      <div className="tiles">
        <Tile label="Cards" value={`${stats.total}/100`} tone={stats.total === 100 ? 'good' : 'bad'} sub={errors ? `${errors} rule problem${errors > 1 ? 's' : ''}` : 'Commander legal'} />
        <Tile label="Lands" value={String(stats.lands)} sub={`≈${stats.suggestedLands} suggested`} />
        <Tile label="Creatures" value={String(creatures)} sub={`avg MV ${stats.avgMv.toFixed(2)}`} />
        <Tile label="Scryfall" value={fmtUsd(stats.priceUsd)} sub={stats.missingUsd ? `${stats.missingUsd} without price` : 'TCGplayer USD'} />
        <Tile label="LGS" value={stats.brlCards ? fmtBrl(stats.priceBrl) : '—'} sub={`${stats.brlCards}/${stats.commanders.length + stats.main.length} cards scraped`} />
      </div>
      <IssueSection issues={issues} />
      <CurveSection {...props} />
      <ColorSection {...props} />
      <TypeSection {...props} />
      <RoleSection {...props} />
      <HandSection stats={stats} />
      {stats.priciest.length > 0 && <PriceSection stats={stats} />}
    </aside>
  );
}
