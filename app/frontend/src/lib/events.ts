import type { Card } from '../types';

/** Tiny pub/sub so hovering a card does not re-render the whole tree. */
function channel<T>() {
  const listeners = new Set<(value: T) => void>();
  return {
    emit(value: T) {
      listeners.forEach((l) => l(value));
    },
    subscribe(l: (value: T) => void) {
      listeners.add(l);
      return () => {
        listeners.delete(l);
      };
    },
  };
}

const hoverChannel = channel<Card | null>();
export const hover = {
  show: (card: Card) => hoverChannel.emit(card),
  hide: () => hoverChannel.emit(null),
  subscribe: hoverChannel.subscribe,
};

export interface Toast {
  id: number;
  text: string;
  kind: 'info' | 'error';
}
const toastChannel = channel<Toast>();
let toastId = 0;
export const toast = {
  info: (text: string) => toastChannel.emit({ id: ++toastId, text, kind: 'info' }),
  error: (err: unknown) =>
    toastChannel.emit({ id: ++toastId, text: err instanceof Error ? err.message : String(err), kind: 'error' }),
  subscribe: toastChannel.subscribe,
};

export const storage = {
  get(key: string, fallback: string): string {
    try {
      return localStorage.getItem(key) ?? fallback;
    } catch {
      return fallback;
    }
  },
  set(key: string, value: string) {
    try {
      localStorage.setItem(key, value);
    } catch {
      /* private mode */
    }
  },
};
