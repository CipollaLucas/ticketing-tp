import { createElement } from 'react';
import { renderToStaticMarkup, renderToString } from 'react-dom/server';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { SESSION_EXPIRED_MESSAGE } from './coreApi';
import { formatEventDate } from './eventApi';
import {
  CarouselView, RecommendationsCarousel, carouselKeyAction, handleCarouselKeyDown, reasonText,
} from './RecommendationsCarousel';
import type { RecommendationReason } from './recommendationsApi';
import { createRecommendationsController, type CarouselState } from './recommendationsController';

const noop = () => undefined;
const view = (state: CarouselState, focusIndex = 0) => renderToStaticMarkup(createElement(CarouselView, {
  state, focusIndex, onKeyDown: noop, onOpen: noop, onRetry: noop, registerCard: () => noop,
}));
const item = (n: number, reasons: RecommendationReason[] = [{ kind: 'popular' }]) => ({
  event: { id: `e${n}`, name: `Evento ${n}`, venue: `Sala ${n}`, start_at: `2027-05-${10 + n}T23:00:00Z`, end_at: null },
  score: 1 / n, reasons,
});
const ready = (count: number, extra: Partial<Extract<CarouselState, { status: 'ready' }>> = {}): CarouselState => ({
  status: 'ready', items: Array.from({ length: count }, (_, i) => item(i + 1)), degraded: false, unavailable: [], ...extra,
});
const json = (data: unknown, status = 200) => ({ ok: status < 400, status, headers: { get: () => null }, json: async () => data });
const body = (count: number, overrides = {}) => ({
  items: Array.from({ length: count }, (_, i) => item(i + 1)), strategy: 'hybrid', degraded: false,
  signals: { semantic: 'ok', lexical: 'ok', history: 'ok', popularity: 'ok', preferences: 'ok' },
  generated_at: '2026-12-12T10:00:00Z', ...overrides,
});
afterEach(() => vi.unstubAllGlobals());

describe('Customers see a recommendation carousel', () => {
  it('Scenario: Customer with recommendations (five cards in API order with name, venue, date and reason)', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json(body(5))));
    const controller = createRecommendationsController({ token: 'tok', role: 'customer' });
    await controller.load();
    const markup = renderToStaticMarkup(createElement(RecommendationsCarousel, { controller, onOpenEvent: noop }));
    expect(markup.match(/class="reco-card"/g)).toHaveLength(5);
    const positions = [1, 2, 3, 4, 5].map(n => markup.indexOf(`Evento ${n}<`));
    expect(positions.every(p => p > 0)).toBe(true);
    expect([...positions].sort((a, b) => a - b)).toEqual(positions);
    for (const n of [1, 2, 3, 4, 5]) {
      expect(markup).toContain(`Sala ${n}<`);
      expect(markup).toContain(formatEventDate(`2027-05-${10 + n}T23:00:00Z`));
    }
    expect(markup.match(/Popular entre otros clientes/g)).toHaveLength(5);
    expect(markup).toContain('Recomendado para vos');
  });

  it('shows only the first reason of a card, written for people', () => {
    const state = ready(1);
    if (state.status !== 'ready') throw new Error('unreachable');
    state.items[0] = item(1, [{ kind: 'same_venue', event_name: 'Jazz en vivo' }, { kind: 'popular' }]);
    const markup = view(state);
    expect(markup).toContain('Mismo lugar que Jazz en vivo');
    expect(markup).not.toContain('Popular entre otros clientes');
  });

  it('describes every reason kind and falls back for unknown ones', () => {
    expect(reasonText({ kind: 'same_organizer', event_name: 'X' })).toBe('Mismo organizador que X');
    expect(reasonText({ kind: 'similar_to_purchase', event_name: 'X' })).toBe('Parecido a X');
    expect(reasonText({ kind: 'matches_preferences', terms: ['teatro', 'humor'] })).toBe('Coincide con tus preferencias: teatro, humor');
    expect(reasonText({ kind: 'matches_preferences' })).toBe('Coincide con tus preferencias');
    expect(reasonText({ kind: 'popular' })).toBe('Popular entre otros clientes');
    expect(reasonText({ kind: 'starting_soon' })).toBe('Empieza pronto');
    expect(reasonText({ kind: 'same_venue' })).toBe('Mismo lugar que un evento anterior');
    expect(reasonText({ kind: 'something_new' })).toBe('something_new');
  });

  it('Scenario: Keyboard navigation (focus order is a roving tabindex; Enter opens the event)', () => {
    const markup = view(ready(3), 1);
    const tabindexes = [...markup.matchAll(/<button[^>]*class="reco-card"[^>]*>/g)].map(m => /tabindex="(-?\d)"/.exec(m[0])?.[1]);
    expect(tabindexes).toEqual(['-1', '0', '-1']);
    expect(markup).toContain('aria-roledescription="carrusel"');

    expect(carouselKeyAction('ArrowRight', 0, 3)).toEqual({ type: 'focus', index: 1 });
    expect(carouselKeyAction('ArrowDown', 0, 3)).toEqual({ type: 'focus', index: 1 });
    expect(carouselKeyAction('ArrowLeft', 2, 3)).toEqual({ type: 'focus', index: 1 });
    expect(carouselKeyAction('ArrowUp', 2, 3)).toEqual({ type: 'focus', index: 1 });
    expect(carouselKeyAction('ArrowLeft', 0, 3)).toEqual({ type: 'focus', index: 0 });
    expect(carouselKeyAction('ArrowRight', 2, 3)).toEqual({ type: 'focus', index: 2 });
    expect(carouselKeyAction('Home', 2, 3)).toEqual({ type: 'focus', index: 0 });
    expect(carouselKeyAction('End', 0, 3)).toEqual({ type: 'focus', index: 2 });
    expect(carouselKeyAction('Enter', 1, 3)).toEqual({ type: 'open', index: 1 });
    expect(carouselKeyAction('a', 1, 3)).toBeNull();
    expect(carouselKeyAction('ArrowRight', 0, 0)).toBeNull();
  });

  it('moves focus with the arrow keys and opens the focused event with Enter, once', () => {
    const items = ready(3);
    if (items.status !== 'ready') throw new Error('unreachable');
    const focus = vi.fn();
    const open = vi.fn();
    const press = (key: string, index: number) => {
      const preventDefault = vi.fn();
      handleCarouselKeyDown({ key, preventDefault }, index, items.items, { focus, open });
      return preventDefault;
    };
    expect(press('ArrowRight', 0)).toHaveBeenCalled();
    expect(focus).toHaveBeenLastCalledWith(1);
    press('ArrowLeft', 1);
    expect(focus).toHaveBeenLastCalledWith(0);
    // preventDefault stops the button's own Enter click, so the event opens exactly once.
    expect(press('Enter', 2)).toHaveBeenCalled();
    expect(open).toHaveBeenCalledTimes(1);
    expect(open).toHaveBeenCalledWith('e3');
    expect(press('Tab', 0)).not.toHaveBeenCalled();
    expect(open).toHaveBeenCalledTimes(1);
  });

  it('Scenario: Not a customer (no carousel and no API call)', async () => {
    const fetcher = vi.fn();
    vi.stubGlobal('fetch', fetcher);
    for (const role of ['event_owner', 'administrator', undefined] as const) {
      const controller = createRecommendationsController({ token: role ? 'tok' : '', role });
      await controller.load();
      const markup = renderToStaticMarkup(createElement(RecommendationsCarousel, { controller, onOpenEvent: noop }));
      expect(markup).toBe('');
    }
    expect(fetcher).not.toHaveBeenCalled();
  });
});

describe('The carousel reports its state truthfully', () => {
  it('Scenario: Degraded response (items plus a brief notice)', async () => {
    const signals = { semantic: 'unavailable', lexical: 'ok', history: 'ok', popularity: 'ok', preferences: 'ok' };
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json(body(2, { degraded: true, signals }))));
    const controller = createRecommendationsController({ token: 'tok', role: 'customer' });
    await controller.load();
    const markup = renderToStaticMarkup(createElement(RecommendationsCarousel, { controller, onOpenEvent: noop }));
    expect(markup.match(/class="reco-card"/g)).toHaveLength(2);
    expect(markup).toContain('Algunas señales no están disponibles');
    expect(view(ready(1))).not.toContain('Algunas señales no están disponibles');
  });

  it.each([404, 503])('Scenario: Route not available (%i hides the carousel; the rest of the page is untouched)', async status => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json({ detail: 'x' }, status)));
    const controller = createRecommendationsController({ token: 'tok', role: 'customer' });
    await controller.load();
    expect(renderToStaticMarkup(createElement(RecommendationsCarousel, { controller, onOpenEvent: noop }))).toBe('');
    const page = renderToStaticMarkup(createElement('main', null,
      createElement(RecommendationsCarousel, { controller, onOpenEvent: noop }), createElement('p', null, 'Catálogo')));
    expect(page).toBe('<main><p>Catálogo</p></main>');
  });

  it('Scenario: Session expired (the existing message instead of recommendations)', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json({ detail: 'Invalid or expired credentials' }, 401)));
    const onSessionExpired = vi.fn();
    const controller = createRecommendationsController({ token: 'tok', role: 'customer', onSessionExpired });
    await controller.load();
    const markup = renderToStaticMarkup(createElement(RecommendationsCarousel, { controller, onOpenEvent: noop }));
    expect(markup).toContain(SESSION_EXPIRED_MESSAGE);
    expect(markup).toContain('role="alert"');
    expect(markup).not.toContain('reco-card');
    expect(onSessionExpired).toHaveBeenCalledTimes(1);
  });

  it('shows loading, empty and error states with accessible roles', () => {
    expect(view({ status: 'idle' })).toContain('Buscando recomendaciones');
    expect(view({ status: 'loading' })).toContain('role="status"');
    const empty = view({ status: 'empty', degraded: false, unavailable: [] });
    expect(empty).toContain('Todavía no tenemos recomendaciones');
    expect(empty).not.toContain('reco-card');
    const degradedEmpty = view({ status: 'empty', degraded: true, unavailable: ['history'] });
    expect(degradedEmpty).toContain('Algunas señales no están disponibles');
    const error = view({ status: 'error', message: 'No pudimos cargar las recomendaciones. Podés reintentar.' });
    expect(error).toContain('role="alert"');
    expect(error).toContain('Reintentar');
    expect(view({ status: 'hidden' })).toBe('');
  });

  it('server-renders through the controller subscription (initial state is loading, not blank)', () => {
    const controller = createRecommendationsController({ token: 'tok', role: 'customer', fetcher: vi.fn() });
    expect(renderToString(createElement(RecommendationsCarousel, { controller, onOpenEvent: noop }))).toContain('Buscando recomendaciones');
  });
});
