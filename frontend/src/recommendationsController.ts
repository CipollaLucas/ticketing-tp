/**
 * State of the recommendations carousel, kept outside React so that every state can be tested
 * without a DOM. The carousel subscribes to it; the preferences panel asks it to reload.
 */
import type { Role } from './coreApi';
import {
  RecommendationsError, fetchRecommendations, unavailableSignals,
  type RecommendationItem,
} from './recommendationsApi';

export type CarouselState =
  | { status: 'idle' }
  | { status: 'loading' }
  | { status: 'ready'; items: RecommendationItem[]; degraded: boolean; unavailable: string[] }
  | { status: 'empty'; degraded: boolean; unavailable: string[] }
  | { status: 'hidden' }
  | { status: 'expired' }
  | { status: 'error'; message: string };

export type RecommendationsController = {
  getState: () => CarouselState;
  subscribe: (listener: () => void) => () => void;
  load: () => Promise<void>;
  dispose: () => void;
};

type Options = {
  token: string;
  role: Role | undefined;
  fetcher?: typeof fetchRecommendations;
  onSessionExpired?: () => void;
};

const ERROR_MESSAGE = 'No pudimos cargar las recomendaciones. Podés reintentar.';

export function isCustomerSession(token: string, role: Role | undefined): boolean {
  return role === 'customer' && token !== '';
}

export function createRecommendationsController(options: Options): RecommendationsController {
  const fetcher = options.fetcher ?? fetchRecommendations;
  const customer = isCustomerSession(options.token, options.role);
  let state: CarouselState = customer ? { status: 'idle' } : { status: 'hidden' };
  let generation = 0;
  let inflight: AbortController | null = null;
  const listeners = new Set<() => void>();

  function set(next: CarouselState) {
    state = next;
    listeners.forEach(listener => listener());
  }

  async function load(): Promise<void> {
    // Only a logged-in customer ever reaches the API.
    if (!customer) return;
    inflight?.abort();
    const controller = new AbortController();
    inflight = controller;
    const mine = ++generation;
    set({ status: 'loading' });
    try {
      const result = await fetcher(options.token, { signal: controller.signal });
      if (mine !== generation) return;
      const unavailable = unavailableSignals(result);
      set(result.items.length
        ? { status: 'ready', items: result.items, degraded: result.degraded, unavailable }
        : { status: 'empty', degraded: result.degraded, unavailable });
    } catch (error) {
      if (mine !== generation) return;
      const kind = error instanceof RecommendationsError ? error.kind : 'error';
      if (kind === 'unauthorized') {
        set({ status: 'expired' });
        options.onSessionExpired?.();
      } else if (kind === 'unavailable' || kind === 'forbidden') {
        set({ status: 'hidden' });
      } else {
        set({ status: 'error', message: ERROR_MESSAGE });
      }
    }
  }

  return {
    getState: () => state,
    subscribe(listener) { listeners.add(listener); return () => { listeners.delete(listener); }; },
    load,
    dispose() { generation++; inflight?.abort(); inflight = null; listeners.clear(); },
  };
}

