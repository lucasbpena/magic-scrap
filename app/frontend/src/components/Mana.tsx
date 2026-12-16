import { createContext, Fragment, useContext, useEffect, useState, type ReactNode } from 'react';
import { api } from '../api';
import type { SymbolInfo } from '../types';

const SymbolCtx = createContext<Record<string, SymbolInfo>>({});

export function SymbolProvider({ children }: { children: ReactNode }) {
  const [map, setMap] = useState<Record<string, SymbolInfo>>({});
  useEffect(() => {
    api.symbols().then(setMap).catch(() => undefined);
  }, []);
  return <SymbolCtx.Provider value={map}>{children}</SymbolCtx.Provider>;
}

/** One Scryfall symbol such as {2}, {W/U}, {T}. */
export function Sym({ s, size = 16 }: { s: string; size?: number }) {
  const info = useContext(SymbolCtx)[s];
  if (!info) {
    return (
      <span className="sym-fallback" style={{ fontSize: size * 0.7, minWidth: size, height: size }}>
        {s.slice(1, -1)}
      </span>
    );
  }
  return <img className="sym" src={info.url} alt={s} title={info.english} width={size} height={size} draggable={false} />;
}

const SYMBOL_SPLIT = /(\{[^}]+\})/g;

/** Text with inline {X} symbols rendered as icons. */
export function ManaText({ text, size = 15 }: { text: string; size?: number }) {
  return (
    <>
      {text.split(SYMBOL_SPLIT).map((part, i) =>
        part.startsWith('{') && part.endsWith('}') ? <Sym key={i} s={part} size={size} /> : <Fragment key={i}>{part}</Fragment>,
      )}
    </>
  );
}

export function ManaCost({ cost, size = 16 }: { cost: string; size?: number }) {
  if (!cost) return null;
  return (
    <span className="mana-cost">
      {cost.split(' // ').map((half, i) => (
        <Fragment key={i}>
          {i > 0 && <span className="cost-sep">//</span>}
          <ManaText text={half} size={size} />
        </Fragment>
      ))}
    </span>
  );
}

/** Oracle text: one paragraph per line, reminder text in italics, symbols inline. */
export function OracleText({ text }: { text: string }) {
  if (!text) return null;
  return (
    <div className="oracle">
      {text.split('\n').map((line, i) => (
        <p key={i}>
          {line.split(/(\([^)]*\))/g).map((seg, j) =>
            seg.startsWith('(') ? (
              <i key={j} className="reminder">
                <ManaText text={seg} size={13} />
              </i>
            ) : (
              <ManaText key={j} text={seg} size={14} />
            ),
          )}
        </p>
      ))}
    </div>
  );
}

export function Identity({ colors, size = 16 }: { colors: string; size?: number }) {
  const list = colors ? [...colors] : ['C'];
  return (
    <span className="identity" aria-label={`Color identity ${colors || 'colorless'}`}>
      {list.map((c) => (
        <Sym key={c} s={`{${c}}`} size={size} />
      ))}
    </span>
  );
}
