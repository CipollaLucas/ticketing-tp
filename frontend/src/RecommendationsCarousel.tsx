import { useRef, useState, useSyncExternalStore } from 'react';
import { formatEventDate } from './eventApi';
import type { RecommendationItem, RecommendationReason } from './recommendationsApi';
import { SESSION_EXPIRED_MESSAGE } from './coreApi';
import type { CarouselState, RecommendationsController } from './recommendationsController';

const DEGRADED_NOTICE = 'Algunas señales no están disponibles: las recomendaciones pueden ser menos precisas.';

export function reasonText(reason: RecommendationReason): string {
  const name = reason.event_name ?? 'un evento anterior';
  switch (reason.kind) {
    case 'same_venue': return `Mismo lugar que ${name}`;
    case 'same_organizer': return `Mismo organizador que ${name}`;
    case 'similar_to_purchase': return `Parecido a ${name}`;
    case 'matches_preferences':
      return reason.terms?.length ? `Coincide con tus preferencias: ${reason.terms.join(', ')}` : 'Coincide con tus preferencias';
    case 'popular': return 'Popular entre otros clientes';
    case 'starting_soon': return 'Empieza pronto';
    default: return reason.kind;
  }
}

export type KeyAction = { type: 'focus'; index: number } | { type: 'open'; index: number };

/** Arrow keys move between cards (no wrap), Home and End jump to the ends, Enter opens. */
export function carouselKeyAction(key: string, index: number, count: number): KeyAction | null {
  if (count < 1) return null;
  const last = count - 1;
  switch (key) {
    case 'ArrowRight': case 'ArrowDown': return { type: 'focus', index: Math.min(index + 1, last) };
    case 'ArrowLeft': case 'ArrowUp': return { type: 'focus', index: Math.max(index - 1, 0) };
    case 'Home': return { type: 'focus', index: 0 };
    case 'End': return { type: 'focus', index: last };
    case 'Enter': return { type: 'open', index };
    default: return null;
  }
}

/**
 * Enter is handled here and its default prevented, so the button's own click does not open the
 * event a second time.
 */
export function handleCarouselKeyDown(
  event: { key: string; preventDefault: () => void },
  index: number,
  items: readonly RecommendationItem[],
  actions: { focus: (index: number) => void; open: (eventId: string) => void },
): void {
  const action = carouselKeyAction(event.key, index, items.length);
  if (!action) return;
  event.preventDefault();
  if (action.type === 'focus') actions.focus(action.index);
  else actions.open(items[action.index].event.id);
}

type ViewProps = {
  state: CarouselState;
  focusIndex: number;
  onKeyDown: (event: { key: string; preventDefault: () => void }, index: number) => void;
  onOpen: (eventId: string) => void;
  onRetry: () => void;
  onFocusCard?: (index: number) => void;
  registerCard: (index: number) => (element: HTMLButtonElement | null) => void;
};

/** Pure rendering of one carousel state: no hooks, so every state renders on the server. */
export function CarouselView({ state, focusIndex, onKeyDown, onOpen, onRetry, onFocusCard, registerCard }: ViewProps) {
  if (state.status === 'hidden') return null;
  const notice = (state.status === 'ready' || state.status === 'empty') && state.degraded
    ? <p className="reco-notice" role="status">{DEGRADED_NOTICE}</p> : null;
  let content;
  if (state.status === 'idle' || state.status === 'loading') {
    content = <p className="reco-state" role="status">Buscando recomendaciones…</p>;
  } else if (state.status === 'expired') {
    content = <p className="reco-state" role="alert">{SESSION_EXPIRED_MESSAGE}</p>;
  } else if (state.status === 'error') {
    content = <div className="reco-state" role="alert"><p>{state.message}</p>
      <button type="button" className="btn btn-outline" onClick={onRetry}>Reintentar</button></div>;
  } else if (state.status === 'empty') {
    content = <p className="reco-state" role="status">Todavía no tenemos recomendaciones para vos. Probá contarnos tus preferencias.</p>;
  } else {
    content = <div role="group" aria-roledescription="carrusel" aria-label="Eventos recomendados">
      <ul className="reco-list">
        {state.items.map((item, index) => {
          const reason = item.reasons[0];
          return <li key={item.event.id}>
            <button type="button" className="reco-card" tabIndex={index === focusIndex ? 0 : -1}
              ref={registerCard(index)} onKeyDown={event => onKeyDown(event, index)} onFocus={() => onFocusCard?.(index)} onClick={() => onOpen(item.event.id)}>
              <strong>{item.event.name}</strong>
              <span>{item.event.venue}</span>
              <time dateTime={item.event.start_at}>{formatEventDate(item.event.start_at)}</time>
              {reason && <em>{reasonText(reason)}</em>}
            </button>
          </li>;
        })}
      </ul>
    </div>;
  }
  return <section className="reco-carousel" aria-labelledby="reco-title">
    <h2 id="reco-title">Recomendado para vos</h2>
    {notice}
    {content}
  </section>;
}

type Props = { controller: RecommendationsController; onOpenEvent: (eventId: string) => void };

export function RecommendationsCarousel({ controller, onOpenEvent }: Props) {
  const state = useSyncExternalStore(controller.subscribe, controller.getState, controller.getState);
  const [focusIndex, setFocusIndex] = useState(0);
  const cards = useRef<(HTMLButtonElement | null)[]>([]);
  const items = state.status === 'ready' ? state.items : [];
  const current = Math.min(focusIndex, Math.max(items.length - 1, 0));
  const focus = (index: number) => { setFocusIndex(index); cards.current[index]?.focus(); };
  return <CarouselView state={state} focusIndex={current}
    onKeyDown={(event, index) => handleCarouselKeyDown(event, index, items, { focus, open: onOpenEvent })}
    onOpen={onOpenEvent} onRetry={() => void controller.load()} onFocusCard={setFocusIndex}
    registerCard={index => element => { cards.current[index] = element; }} />;
}
