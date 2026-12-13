import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ApiError, SESSION_EXPIRED_MESSAGE } from './coreApi';
import {
  PREFERENCES_MAX_LENGTH, PreferencesView, initialPreferencesState, loadStoredPreferences,
  reducePreferences, submitPreferences, type PreferencesState,
} from './PreferencesPanel';
import { createRecommendationsController } from './recommendationsController';

const noop = () => undefined;
const view = (state: PreferencesState) =>
  renderToStaticMarkup(createElement(PreferencesView, { state, onChange: noop, onSubmit: noop, onRetry: noop }));
const json = (data: unknown, status = 200) => ({ ok: status < 400, status, headers: { get: () => null }, json: async () => data });
const recs = {
  items: [{ event: { id: 'e1', name: 'Stand-up', venue: 'Sala', start_at: '2027-05-15T23:00:00Z', end_at: null }, score: 1, reasons: [{ kind: 'popular' }] }],
  strategy: 'hybrid', degraded: false,
  signals: { semantic: 'ok', lexical: 'ok', history: 'ok', popularity: 'ok', preferences: 'ok' },
  generated_at: '2026-12-12T10:00:00Z',
};
afterEach(() => vi.unstubAllGlobals());

describe('Customers edit their preferences', () => {
  it('shows the stored text in a labelled field with a 500-character counter', () => {
    expect(PREFERENCES_MAX_LENGTH).toBe(500);
    const state = reducePreferences(initialPreferencesState, { type: 'loaded', text: 'teatro y jazz' });
    const markup = view(state);
    expect(markup).toMatch(/<label[^>]*for="prefs-text"/);
    expect(markup).toMatch(/<textarea[^>]*id="prefs-text"/);
    expect(markup).not.toMatch(/maxLength/i);
    expect(markup).toContain('aria-invalid="false"');
    expect(markup).toContain('>teatro y jazz</textarea>');
    expect(markup).toContain('13 / 500');
  });

  it('does not truncate: past 500 characters it flags the field and blocks saving', () => {
    const ok = view(reducePreferences(initialPreferencesState, { type: 'loaded', text: 'a'.repeat(500) }));
    expect(ok).toContain('500 / 500');
    expect(ok).not.toMatch(/<button[^>]*disabled/);
    const over = view(reducePreferences(initialPreferencesState, { type: 'edit', text: 'a'.repeat(501) }));
    expect(over).toContain('501 / 500');
    expect(over).toContain('Máximo 500 caracteres');
    expect(over).toContain('aria-invalid="true"');
    expect(over).toMatch(/<button[^>]*disabled/);
    expect(over).toContain('a'.repeat(501));
    // 300 emoji are 600 UTF-16 units but 300 characters for the server: within the limit.
    const emoji = view(reducePreferences(initialPreferencesState, { type: 'edit', text: '🎭'.repeat(300) }));
    expect(emoji).toContain('300 / 500');
    expect(emoji).not.toMatch(/<button[^>]*disabled/);
  });

  it('counts characters the way the server does (code points, not UTF-16 units)', () => {
    const state = reducePreferences(initialPreferencesState, { type: 'edit', text: '🎭🎭' });
    expect(view(state)).toContain('2 / 500');
  });

  it('loads the stored text and hides the panel when the route is not available', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json({ text: 'jazz', updated_at: null })));
    expect(await loadStoredPreferences('tok')).toEqual({ type: 'loaded', text: 'jazz' });
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json({ detail: 'Not Found' }, 404)));
    expect(await loadStoredPreferences('tok')).toEqual({ type: 'hidden' });
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json({ detail: 'x' }, 503)));
    expect(await loadStoredPreferences('tok')).toEqual({ type: 'hidden' });
    expect(view(reducePreferences(initialPreferencesState, { type: 'hidden' }))).toBe('');
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json({ detail: 'x' }, 401)));
    expect(await loadStoredPreferences('tok')).toEqual({ type: 'load-failed', message: SESSION_EXPIRED_MESSAGE, expired: true });
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('offline')));
    expect(await loadStoredPreferences('tok')).toMatchObject({ type: 'load-failed', expired: false });
  });

  it('Scenario: the stored preferences cannot be loaded (a load failure is not reported as a failed save)', async () => {
    // The Gateway answers 504 when Recommendations is down; a 500 behaves the same.
    for (const status of [500, 504]) {
      vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json({}, status)));
      const action = await loadStoredPreferences('tok');
      expect(action).toEqual({ type: 'load-failed', message: `Error HTTP ${status}`, expired: false });
      const state = reducePreferences(initialPreferencesState, action);
      expect(state.status).toBe('load-error');
      const markup = view(state);
      expect(markup).toContain('No pudimos cargar tus preferencias guardadas');
      expect(markup).toContain(`Error HTTP ${status}`);
      expect(markup).not.toContain('No se guardaron');
      expect(markup).toContain('role="alert"');
      expect(markup).toContain('Reintentar');
      // Nothing was loaded, so a save would silently replace text the customer never saw.
      expect(markup).toMatch(/<textarea[^>]*disabled/);
      expect(markup).toMatch(/<button[^>]*type="submit"[^>]*disabled/);
    }
  });

  it('keeps the save-failure message for a failed save and offers no retry there', () => {
    let state = reducePreferences(initialPreferencesState, { type: 'loaded', text: 'jazz' });
    state = reducePreferences(state, { type: 'failed', message: 'Error HTTP 500', expired: false });
    const markup = view(state);
    expect(markup).toContain('No se guardaron tus preferencias: Error HTTP 500');
    expect(markup).not.toContain('No pudimos cargar');
    expect(markup).not.toContain('Reintentar');
  });

  it('retrying a failed load goes back to loading and then shows the loaded text', () => {
    let state = reducePreferences(initialPreferencesState, { type: 'load-failed', message: 'Error HTTP 504', expired: false });
    expect(state.status).toBe('load-error');
    state = reducePreferences(state, { type: 'retry' });
    expect(state).toMatchObject({ status: 'loading', error: '' });
    state = reducePreferences(state, { type: 'loaded', text: 'jazz' });
    expect(state).toMatchObject({ status: 'idle', text: 'jazz', error: '' });
    expect(view(state)).not.toContain('Reintentar');
  });

  it('shows no retry when the load failed because the session expired', () => {
    const state = reducePreferences(initialPreferencesState, { type: 'load-failed', message: SESSION_EXPIRED_MESSAGE, expired: true });
    expect(view(state)).toContain(SESSION_EXPIRED_MESSAGE);
    expect(view(state)).not.toContain('Reintentar');
  });

  it('Scenario: Save preferences (confirms the save and reloads the carousel)', async () => {
    const text = 'stand-up comedy and theatre';
    const fetcher = vi.fn((url: string, init: { method: string }) => Promise.resolve(
      url.includes('/preferences') && init.method === 'PUT' ? json({ text, updated_at: '2026-12-12T10:00:00Z' }) : json(recs)));
    vi.stubGlobal('fetch', fetcher);
    const controller = createRecommendationsController({ token: 'tok', role: 'customer' });
    await controller.load();
    const recommendationCalls = () => fetcher.mock.calls.filter(([url]) => url.includes('/me/recommendations')).length;
    expect(recommendationCalls()).toBe(1);

    const action = await submitPreferences('tok', text, { onSaved: () => controller.load() });

    const put = fetcher.mock.calls.find(([, init]) => init.method === 'PUT');
    expect(JSON.parse((put?.[1] as unknown as { body: string }).body)).toEqual({ text });
    expect(action).toEqual({ type: 'saved', text });
    expect(recommendationCalls()).toBe(2);
    await vi.waitFor(() => expect(controller.getState().status).toBe('ready'));

    let state = reducePreferences(reducePreferences(initialPreferencesState, { type: 'edit', text }), { type: 'saving' });
    expect(view(state)).toContain('disabled');
    state = reducePreferences(state, action);
    const markup = view(state);
    expect(state.status).toBe('saved');
    expect(markup).toContain('Preferencias guardadas');
    expect(markup).toContain(`>${text}</textarea>`);
  });

  it('does not reload the carousel when the save fails', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json({ detail: 'Preferences must be at most 500 characters' }, 422)));
    const onSaved = vi.fn();
    const action = await submitPreferences('tok', 'x', { onSaved });
    expect(action.type).toBe('failed');
    expect(onSaved).not.toHaveBeenCalled();
  });

  it('Scenario: Validation error (shows the error, keeps the text, does not claim success)', async () => {
    const text = 'a'.repeat(300) + ' teatro';
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json({ detail: 'Preferences must be at most 500 characters' }, 422)));
    const action = await submitPreferences('tok', text, { onSaved: noop });
    expect(action).toEqual({ type: 'failed', message: 'Preferences must be at most 500 characters', expired: false });

    let state = reducePreferences(initialPreferencesState, { type: 'edit', text });
    state = reducePreferences(state, { type: 'saving' });
    state = reducePreferences(state, action);
    expect(state.text).toBe(text);
    expect(state.status).toBe('error');
    const markup = view(state);
    expect(markup).toContain('role="alert"');
    expect(markup).toContain('Preferences must be at most 500 characters');
    expect(markup).toContain(`>${text}</textarea>`);
    expect(markup).not.toContain('Preferencias guardadas');
  });

  it('uses a Spanish fallback for a 422 whose body is not a string, and reports session expiry', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json({ detail: [{ loc: ['body', 'text'], msg: 'm', type: 't' }] }, 422)));
    expect(await submitPreferences('tok', 'x', { onSaved: noop })).toMatchObject({ type: 'failed', message: 'Los datos enviados no son válidos.' });
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json({ detail: 'x' }, 401)));
    expect(await submitPreferences('tok', 'x', { onSaved: noop })).toEqual({ type: 'failed', message: SESSION_EXPIRED_MESSAGE, expired: true });
    const save = vi.fn().mockRejectedValue(new ApiError(0, 'No se pudo conectar con el servidor. Podés reintentar la operación.'));
    expect(await submitPreferences('tok', 'x', { onSaved: noop, save })).toMatchObject({ type: 'failed', expired: false });
  });

  it('editing after a result clears it, and the field is never cleared by an error', () => {
    let state = reducePreferences(initialPreferencesState, { type: 'edit', text: 'a' });
    state = reducePreferences(state, { type: 'failed', message: 'no', expired: false });
    expect(state.text).toBe('a');
    state = reducePreferences(state, { type: 'edit', text: 'ab' });
    expect(state).toMatchObject({ text: 'ab', status: 'idle' });
  });
});
