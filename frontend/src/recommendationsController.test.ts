import { describe, expect, it, vi } from 'vitest';
import { SESSION_EXPIRED_MESSAGE } from './coreApi';
import { RecommendationsError, type Recommendations } from './recommendationsApi';
import { createRecommendationsController, type CarouselState } from './recommendationsController';

const item = (n: number) => ({
  event: { id: `e${n}`, name: `Evento ${n}`, venue: `Sala ${n}`, start_at: '2027-05-15T23:00:00Z', end_at: null },
  score: 1 / n, reasons: [{ kind: 'popular' }],
});
const result = (count: number, overrides: Partial<Recommendations> = {}): Recommendations => ({
  items: Array.from({ length: count }, (_, i) => item(i + 1)), strategy: 'hybrid', degraded: false,
  signals: { semantic: 'ok', lexical: 'ok', history: 'ok', popularity: 'ok', preferences: 'ok' },
  generated_at: '2026-12-12T10:00:00Z', ...overrides,
});
const customer = { token: 'tok', role: 'customer' as const };

describe('recommendations controller', () => {
  it('goes from idle to loading to ready with the items in the API order', async () => {
    const fetcher = vi.fn().mockResolvedValue(result(5));
    const controller = createRecommendationsController({ ...customer, fetcher });
    const seen: CarouselState['status'][] = [controller.getState().status];
    controller.subscribe(() => seen.push(controller.getState().status));
    await controller.load();
    expect(seen).toEqual(['idle', 'loading', 'ready']);
    const state = controller.getState();
    expect(state.status === 'ready' && state.items.map(i => i.event.id)).toEqual(['e1', 'e2', 'e3', 'e4', 'e5']);
    expect(fetcher).toHaveBeenCalledWith('tok', expect.objectContaining({ signal: expect.any(AbortSignal) }));
  });

  it('is empty when the API returns no items', async () => {
    const controller = createRecommendationsController({ ...customer, fetcher: vi.fn().mockResolvedValue(result(0)) });
    await controller.load();
    expect(controller.getState()).toMatchObject({ status: 'empty', degraded: false });
  });

  it('keeps the items of a degraded response and names the unavailable signals', async () => {
    const signals = { semantic: 'unavailable', lexical: 'ok', history: 'ok', popularity: 'ok', preferences: 'ok' };
    const controller = createRecommendationsController({
      ...customer, fetcher: vi.fn().mockResolvedValue(result(3, { degraded: true, signals })),
    });
    await controller.load();
    const state = controller.getState();
    expect(state).toMatchObject({ status: 'ready', degraded: true, unavailable: ['semantic'] });
    expect(state.status === 'ready' && state.items).toHaveLength(3);
  });

  it.each(['unavailable', 'forbidden'] as const)('hides itself on %s (404, 503 or 403)', async kind => {
    const fetcher = vi.fn().mockRejectedValue(new RecommendationsError(kind, 'x', 404));
    const controller = createRecommendationsController({ ...customer, fetcher });
    await controller.load();
    expect(controller.getState()).toEqual({ status: 'hidden' });
  });

  it('shows the expired-session state on 401 and tells the application', async () => {
    const onSessionExpired = vi.fn();
    const fetcher = vi.fn().mockRejectedValue(new RecommendationsError('unauthorized', SESSION_EXPIRED_MESSAGE, 401));
    const controller = createRecommendationsController({ ...customer, fetcher, onSessionExpired });
    await controller.load();
    expect(controller.getState()).toEqual({ status: 'expired' });
    expect(onSessionExpired).toHaveBeenCalledTimes(1);
  });

  it.each(['network', 'error', 'invalid'] as const)('reports an error on %s and can retry', async kind => {
    const fetcher = vi.fn().mockRejectedValueOnce(new RecommendationsError(kind, 'falló'))
      .mockResolvedValueOnce(result(1));
    const controller = createRecommendationsController({ ...customer, fetcher });
    await controller.load();
    expect(controller.getState()).toMatchObject({ status: 'error' });
    await controller.load();
    expect(controller.getState().status).toBe('ready');
  });

  it.each([
    ['event owner', 'event_owner'], ['administrator', 'administrator'], ['visitor', undefined],
  ] as const)('calls nothing and stays hidden for a %s', async (_name, role) => {
    const fetcher = vi.fn();
    const controller = createRecommendationsController({ token: role ? 'tok' : '', role, fetcher });
    expect(controller.getState()).toEqual({ status: 'hidden' });
    await controller.load();
    expect(fetcher).not.toHaveBeenCalled();
    expect(controller.getState()).toEqual({ status: 'hidden' });
  });

  it('ignores a slow answer that a newer load superseded, and a disposed controller', async () => {
    let resolveFirst: (value: Recommendations) => void = () => undefined;
    const fetcher = vi.fn()
      .mockImplementationOnce(() => new Promise<Recommendations>(resolve => { resolveFirst = resolve; }))
      .mockResolvedValueOnce(result(2));
    const controller = createRecommendationsController({ ...customer, fetcher });
    const first = controller.load();
    await controller.load();
    resolveFirst(result(5));
    await first;
    const state = controller.getState();
    expect(state.status === 'ready' && state.items).toHaveLength(2);
    controller.dispose();
    const signal = fetcher.mock.calls[1][1].signal as AbortSignal;
    expect(signal.aborted).toBe(true);
  });
});
