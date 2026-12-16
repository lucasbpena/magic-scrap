import { useEffect } from 'react';
import { api } from '../api';
import { toast } from '../lib/events';
import type { Status } from '../types';

export function DatabasePage({ status, refresh }: { status: Status | null; refresh: () => void }) {
  const running = status?.sync.running ?? false;
  useEffect(() => {
    if (!running) return;
    const t = setInterval(refresh, 1500);
    return () => clearInterval(t);
  }, [running, refresh]);

  const sync = (force: boolean) => api.sync(force).then(refresh, toast.error);
  const reloadLgs = () =>
    api.reloadLgs().then((r) => {
      toast.info(`${r.prices} LGS price keys loaded`);
      refresh();
    }, toast.error);

  if (!status) return <div className="page-msg muted">Loading…</div>;
  const rows: [string, string][] = [
    ['Cards (one per oracle card)', status.cards.toLocaleString()],
    ['Printings cached', status.printings.toLocaleString()],
    ['Bulk file date', status.bulk_updated_at ? new Date(status.bulk_updated_at).toLocaleString() : 'never synced'],
    ['Role tags (ramp, draw, removal…)', `${status.role_tags.toLocaleString()} · ${status.roles_updated_at ? new Date(status.roles_updated_at).toLocaleDateString() : 'not synced (text heuristics used)'}`],
    ['Mana symbols', String(status.symbols)],
    ['Images cached', `${status.images.toLocaleString()} files · ${status.images_mb} MB`],
    ['LGS prices (Stage 04)', `${status.lgs_prices.toLocaleString()} cards with an in-stock R$ price`],
    ['Database file', status.db_path],
  ];
  return (
    <div className="db-page">
      <h1>Card database</h1>
      <p className="muted">
        Card data comes from Scryfall's <em>Oracle Cards</em> bulk file (one recognizable printing per card) and lives in a local SQLite file.
        Images download from Scryfall's CDN the first time they are shown and are kept on disk. Printings, and cards missing from the bulk file, are fetched from the API on demand.
      </p>
      <table className="facts-table">
        <tbody>
          {rows.map(([k, v]) => (
            <tr key={k}>
              <th>{k}</th>
              <td>{v}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="row gap">
        <button className="btn btn-primary" onClick={() => sync(false)} disabled={running}>
          {running ? 'Syncing…' : 'Sync with Scryfall'}
        </button>
        <button className="btn" onClick={() => sync(true)} disabled={running}>
          Force full reload
        </button>
        <button className="btn" onClick={reloadLgs}>
          Reload LGS prices
        </button>
      </div>
      {(running || status.sync.log.length > 0 || status.sync.error) && (
        <pre className="sync-log">
          {status.sync.log.join('\n')}
          {status.sync.error && `\nError: ${status.sync.error}`}
        </pre>
      )}
      <p className="muted small">
        The same sync runs from the terminal: <code>uv run _shared/scryfall.py sync</code>. Scryfall updates the bulk file daily; syncing once a week is plenty.
      </p>
    </div>
  );
}
