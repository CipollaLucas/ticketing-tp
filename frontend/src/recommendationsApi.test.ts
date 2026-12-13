import { afterEach, describe, expect, it, vi } from 'vitest';
import { ApiError, SESSION_EXPIRED_MESSAGE } from './coreApi';
import {
  RecommendationsError, fetchPreferences, fetchRecommendations, savePreferences, unavailableSignals,
} from './recommendationsApi';

const json = (data: unknown, status = 200) => ({
  ok: status < 400, status, headers: { get: () => null }, json: async () => data,
});
const item = (n: number) => ({
  event: { id: `e${n}`, name: `Evento ${n}`, venue: `Sala ${n}`, start_at: '2027-05-15T23:00:00Z', end_at: null, owner_id: 'o1' },
  score: 0.5 / n,
  reasons: [{ kind: 'popular' }],
});
const body = (overrides: Record<string, unknown> = {}) => ({
  items: [item(1), item(2)], strategy: 'hybrid', degraded: false,
  signals: { semantic: 'ok', lexical: 'ok', history: 'ok', popularity: 'ok', preferences: 'ok' },
  generated_at: '2026-12-12T10:00:00Z', ...overrides,
});
const kindOf = async (promise: Promise<unknown>) => {
  try { await promise; } catch (error) {
    expect(error).toBeInstanceOf(RecommendationsError);
    return (error as RecommendationsError).kind;
  }
  throw new Error('expected a rejection');
};
afterEach(() => vi.unstubAllGlobals());

describe('recommendations API client', () => {
  it('calls the customer route with the bearer token and keeps the API order', async () => {
    const mocked = vi.fn().mockResolvedValue(json(body()));
    vi.stubGlobal('fetch', mocked);
    const result = await fetchRecommendations('tok', { limit: 5 });
    expect(mocked.mock.calls[0][0]).toContain('/api/v1/me/recommendations?limit=5');
    expect(mocked.mock.calls[0][1].headers.Authorization).toBe('Bearer tok');
    expect(mocked.mock.calls[0][1].method).toBe('GET');
    expect(result.items.map(i => i.event.id)).toEqual(['e1', 'e2']);
    expect(result.degraded).toBe(false);
    expect(result.strategy).toBe('hybrid');
  });

  it('does not send If-None-Match itself: the browser revalidates the private ETag', async () => {
    const mocked = vi.fn().mockResolvedValue(json(body()));
    vi.stubGlobal('fetch', mocked);
    await fetchRecommendations('tok');
    expect(mocked.mock.calls[0][1].headers['If-None-Match']).toBeUndefined();
  });

  it('passes the abort signal to fetch', async () => {
    const mocked = vi.fn().mockResolvedValue(json(body()));
    vi.stubGlobal('fetch', mocked);
    const controller = new AbortController();
    await fetchRecommendations('tok', { signal: controller.signal });
    expect(mocked.mock.calls[0][1].signal).toBe(controller.signal);
  });

  it('maps a degraded response and names the unavailable signals', async () => {
    const signals = { semantic: 'unavailable', lexical: 'ok', history: 'unavailable', popularity: 'ok', preferences: 'disabled' };
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json(body({ degraded: true, signals }))));
    const result = await fetchRecommendations('tok');
    expect(result.degraded).toBe(true);
    expect(result.items).toHaveLength(2);
    expect(unavailableSignals(result)).toEqual(['semantic', 'history']);
  });

  it('accepts an empty list', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json(body({ items: [] }))));
    expect((await fetchRecommendations('tok')).items).toEqual([]);
  });

  it('maps 401 to unauthorized', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json({ detail: 'Invalid or expired credentials' }, 401)));
    expect(await kindOf(fetchRecommendations('tok'))).toBe('unauthorized');
    const error = await fetchRecommendations('tok').catch(e => e);
    expect(error.message).toBe(SESSION_EXPIRED_MESSAGE);
  });

  it('maps 404 (Legacy has no route) and 503 to unavailable', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json({ detail: 'Not Found' }, 404)));
    expect(await kindOf(fetchRecommendations('tok'))).toBe('unavailable');
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json({ detail: 'Recommendations are temporarily unavailable' }, 503)));
    expect(await kindOf(fetchRecommendations('tok'))).toBe('unavailable');
  });

  it('maps 403 to forbidden and other statuses or network failures to error kinds', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json({ detail: 'The customer role is required' }, 403)));
    expect(await kindOf(fetchRecommendations('tok'))).toBe('forbidden');
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json({}, 500)));
    expect(await kindOf(fetchRecommendations('tok'))).toBe('error');
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('offline')));
    expect(await kindOf(fetchRecommendations('tok'))).toBe('network');
  });

  it('rejects a response whose shape is not the contract', async () => {
    const broken = [
      { ...body(), items: 'nope' },
      { ...body(), degraded: 'no' },
      { ...body(), signals: null },
      { ...body(), strategy: 3 },
      { ...body(), items: [{ ...item(1), event: { id: 'e1', venue: 'x', start_at: 'y' } }] },
      { ...body(), items: [{ ...item(1), reasons: [{ nokind: true }] }] },
      { ...body(), items: [{ ...item(1), score: 'high' }] },
      null,
    ];
    for (const payload of broken) {
      vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json(payload)));
      expect(await kindOf(fetchRecommendations('tok'))).toBe('invalid');
    }
  });
});

describe('preferences API client', () => {
  it('reads the stored text with no-store semantics handled by the server', async () => {
    const mocked = vi.fn().mockResolvedValue(json({ text: 'jazz', updated_at: '2026-12-12T10:00:00Z' }));
    vi.stubGlobal('fetch', mocked);
    expect(await fetchPreferences('tok')).toEqual({ text: 'jazz', updated_at: '2026-12-12T10:00:00Z' });
    expect(mocked.mock.calls[0][0]).toContain('/api/v1/me/preferences');
    expect(mocked.mock.calls[0][1].headers.Authorization).toBe('Bearer tok');
  });

  it('saves with PUT and a JSON body', async () => {
    const mocked = vi.fn().mockResolvedValue(json({ text: 'stand-up comedy and theatre', updated_at: null }));
    vi.stubGlobal('fetch', mocked);
    const saved = await savePreferences('tok', 'stand-up comedy and theatre');
    expect(mocked.mock.calls[0][1].method).toBe('PUT');
    expect(JSON.parse(mocked.mock.calls[0][1].body)).toEqual({ text: 'stand-up comedy and theatre' });
    expect(mocked.mock.calls[0][1].headers['Content-Type']).toBe('application/json');
    expect(saved.text).toBe('stand-up comedy and theatre');
  });

  it('surfaces the 422 detail (string and validation-array bodies) as an ApiError', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json({ detail: 'Preferences must be at most 500 characters' }, 422)));
    await expect(savePreferences('tok', 'x')).rejects.toMatchObject({ status: 422, message: 'Preferences must be at most 500 characters' });
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json({ detail: [{ loc: ['body', 'text'], msg: 'Field required', type: 'missing' }] }, 422)));
    const error = await savePreferences('tok', 'x').catch(e => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error.status).toBe(422);
    expect(error.message).not.toBe('');
  });

  it('rejects a preferences response without text', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json({ nope: 1 })));
    expect(await kindOf(fetchPreferences('tok'))).toBe('invalid');
  });
});
