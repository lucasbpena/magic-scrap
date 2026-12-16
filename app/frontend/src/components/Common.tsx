import { useEffect, useLayoutEffect, useRef, useState, type DragEvent, type ReactNode } from 'react';
import { img, type ImageSize } from '../api';
import { hover, toast, type Toast } from '../lib/events';
import type { Card } from '../types';

interface CardImageProps {
  card: Card;
  size?: ImageSize;
  face?: number;
  className?: string;
  preview?: boolean;
  onClick?: () => void;
  draggable?: boolean;
  onDragStart?: (e: DragEvent<HTMLImageElement>) => void;
}

export function CardImage({ card, size = 'normal', face = 0, className = '', preview = true, onClick, draggable, onDragStart }: CardImageProps) {
  return (
    <img
      className={`card-img ${className}`}
      src={img(card.id, size, face)}
      alt={card.name}
      loading="lazy"
      decoding="async"
      draggable={draggable ?? false}
      onDragStart={onDragStart}
      onClick={onClick}
      onMouseEnter={preview ? () => hover.show(card) : undefined}
      onMouseLeave={preview ? hover.hide : undefined}
    />
  );
}

/** Large image that follows the cursor while a card is hovered (both faces for DFCs). */
export function HoverPreview() {
  const [card, setCard] = useState<Card | null>(null);
  const ref = useRef<HTMLDivElement>(null);
  const pos = useRef({ x: 0, y: 0 });

  const place = () => {
    const el = ref.current;
    if (!el) return;
    const { x: mx, y: my } = pos.current;
    const w = el.offsetWidth;
    const h = el.offsetHeight;
    let x = mx + 28;
    if (x + w > window.innerWidth - 8) x = mx - 28 - w;
    const y = Math.max(8, Math.min(window.innerHeight - h - 8, my - h / 2));
    el.style.transform = `translate(${Math.max(8, x)}px, ${y}px)`;
  };

  useEffect(() => hover.subscribe(setCard), []);
  useEffect(() => {
    const move = (e: MouseEvent) => {
      pos.current = { x: e.clientX, y: e.clientY };
      place();
    };
    const hide = () => setCard(null);
    window.addEventListener('mousemove', move, { passive: true });
    window.addEventListener('mousedown', hide);
    window.addEventListener('dragstart', hide);
    window.addEventListener('scroll', hide, true);
    return () => {
      window.removeEventListener('mousemove', move);
      window.removeEventListener('mousedown', hide);
      window.removeEventListener('dragstart', hide);
      window.removeEventListener('scroll', hide, true);
    };
  }, []);
  useLayoutEffect(place, [card]);

  if (!card) return null;
  const faces = card.image_faces > 1 ? [0, 1] : [0];
  return (
    <div ref={ref} className="hover-preview" aria-hidden>
      {faces.map((f) => (
        <img key={f} src={img(card.id, 'normal', f)} alt="" />
      ))}
    </div>
  );
}

export function Modal({ title, onClose, children, wide = false }: { title: ReactNode; onClose: () => void; children: ReactNode; wide?: boolean }) {
  useEffect(() => {
    const key = (e: KeyboardEvent) => e.key === 'Escape' && onClose();
    window.addEventListener('keydown', key);
    return () => window.removeEventListener('keydown', key);
  }, [onClose]);
  return (
    <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className={`modal ${wide ? 'modal-wide' : ''}`} role="dialog" aria-modal="true">
        <header className="modal-head">
          <h2>{title}</h2>
          <button className="icon-btn" onClick={onClose} aria-label="Close">
            ✕
          </button>
        </header>
        <div className="modal-body">{children}</div>
      </div>
    </div>
  );
}

export function Toasts() {
  const [items, setItems] = useState<Toast[]>([]);
  useEffect(
    () =>
      toast.subscribe((t) => {
        setItems((list) => [...list, t]);
        setTimeout(() => setItems((list) => list.filter((x) => x.id !== t.id)), t.kind === 'error' ? 6000 : 2600);
      }),
    [],
  );
  return (
    <div className="toasts" role="status" aria-live="polite">
      {items.map((t) => (
        <div key={t.id} className={`toast toast-${t.kind}`}>
          {t.kind === 'error' ? '⚠ ' : ''}
          {t.text}
        </div>
      ))}
    </div>
  );
}

export function Segmented<T extends string>({ value, options, onChange, label }: { value: T; options: [T, string][]; onChange: (v: T) => void; label: string }) {
  return (
    <div className="segmented" role="radiogroup" aria-label={label}>
      {options.map(([v, text]) => (
        <button key={v} role="radio" aria-checked={value === v} className={value === v ? 'on' : ''} onClick={() => onChange(v)}>
          {text}
        </button>
      ))}
    </div>
  );
}

export function useDebounced<T>(value: T, ms: number): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}
