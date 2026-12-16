import { useCallback, useEffect, useState } from 'react';
import { api } from './api';
import { HoverPreview, Toasts } from './components/Common';
import { SymbolProvider } from './components/Mana';
import { storage } from './lib/events';
import { DatabasePage } from './pages/DatabasePage';
import { DeckListPage } from './pages/DeckListPage';
import { DeckPage } from './pages/DeckPage';
import type { Status } from './types';

function useHash() {
  const [hash, setHash] = useState(location.hash);
  useEffect(() => {
    const onChange = () => setHash(location.hash);
    window.addEventListener('hashchange', onChange);
    return () => window.removeEventListener('hashchange', onChange);
  }, []);
  return hash;
}

type Theme = 'system' | 'light' | 'dark';

function useTheme(): [Theme, () => void] {
  const [theme, setTheme] = useState<Theme>(() => storage.get('theme', 'system') as Theme);
  useEffect(() => {
    if (theme === 'system') document.documentElement.removeAttribute('data-theme');
    else document.documentElement.setAttribute('data-theme', theme);
    storage.set('theme', theme);
  }, [theme]);
  const next = () => setTheme((t) => (t === 'system' ? 'dark' : t === 'dark' ? 'light' : 'system'));
  return [theme, next];
}

export function App() {
  const hash = useHash();
  const [theme, nextTheme] = useTheme();
  const [status, setStatus] = useState<Status | null>(null);
  const refresh = useCallback(() => {
    api.status().then(setStatus, () => setStatus(null));
  }, []);
  useEffect(refresh, [refresh]);

  const deckMatch = hash.match(/^#\/deck\/(\d+)/);
  const page = deckMatch ? 'deck' : hash.startsWith('#/db') ? 'db' : 'decks';

  return (
    <SymbolProvider>
      <nav className="topbar">
        <a className="brand" href="#/">
          <span className="brand-mark" aria-hidden>
            ◆
          </span>
          magic-scrap <span className="muted brand-sub">decks</span>
        </a>
        <a className={`nav-link ${page === 'decks' ? 'on' : ''}`} href="#/">
          Decks
        </a>
        <a className={`nav-link ${page === 'db' ? 'on' : ''}`} href="#/db">
          Card database
          {status && status.cards < 1000 && <span className="dot-warn" title="Card database not synced" />}
        </a>
        <span className="spacer" />
        {status && <span className="muted small topbar-extra">{status.cards.toLocaleString()} cards</span>}
        <button className="icon-btn" onClick={nextTheme} title={`Theme: ${theme}`} aria-label={`Theme: ${theme}`}>
          {theme === 'dark' ? '☾' : theme === 'light' ? '☀' : '◐'}
        </button>
      </nav>
      {page === 'deck' && <DeckPage key={deckMatch![1]} deckId={Number(deckMatch![1])} />}
      {page === 'db' && <DatabasePage status={status} refresh={refresh} />}
      {page === 'decks' && <DeckListPage status={status} />}
      <HoverPreview />
      <Toasts />
    </SymbolProvider>
  );
}
