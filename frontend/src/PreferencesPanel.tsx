import { useEffect, useReducer, type FormEvent } from 'react';
import { ApiError, SESSION_EXPIRED_MESSAGE } from './coreApi';
import { fetchPreferences, savePreferences } from './recommendationsApi';

export const PREFERENCES_MAX_LENGTH = 500;

export type PreferencesState = {
  text: string;
  status: 'loading' | 'idle' | 'saving' | 'saved' | 'error' | 'hidden';
  error: string;
};
export type PreferencesAction =
  | { type: 'loaded'; text: string }
  | { type: 'hidden' }
  | { type: 'edit'; text: string }
  | { type: 'saving' }
  | { type: 'saved'; text: string }
  | { type: 'failed'; message: string; expired: boolean };

export const initialPreferencesState: PreferencesState = { text: '', status: 'loading', error: '' };

/** The typed text is only ever replaced by an edit, a load or a confirmed save, never by an error. */
export function reducePreferences(state: PreferencesState, action: PreferencesAction): PreferencesState {
  switch (action.type) {
    case 'loaded': return state.status === 'loading' ? { text: action.text, status: 'idle', error: '' } : state;
    case 'hidden': return { ...state, status: 'hidden' };
    case 'edit': return { text: action.text, status: 'idle', error: '' };
    case 'saving': return { ...state, status: 'saving', error: '' };
    case 'saved': return { text: action.text, status: 'saved', error: '' };
    case 'failed': return { ...state, status: 'error', error: action.message };
  }
}

function failed(error: unknown): Extract<PreferencesAction, { type: 'failed' }> {
  if (!(error instanceof ApiError)) throw error;
  if (error.status === 401) return { type: 'failed', message: SESSION_EXPIRED_MESSAGE, expired: true };
  return { type: 'failed', message: error.message, expired: false };
}

export async function loadStoredPreferences(token: string, signal?: AbortSignal): Promise<PreferencesAction> {
  try {
    return { type: 'loaded', text: (await fetchPreferences(token, signal)).text };
  } catch (error) {
    if (error instanceof ApiError && (error.status === 404 || error.status === 503)) return { type: 'hidden' };
    return failed(error instanceof ApiError ? error : new ApiError(0, 'No pudimos cargar tus preferencias guardadas.'));
  }
}

/**
 * Saves, and only after a confirmed save asks for the carousel to reload. The reload is not
 * awaited: the confirmation must not wait for a slow recomputation.
 */
export async function submitPreferences(
  token: string, text: string,
  options: { onSaved: () => unknown; save?: typeof savePreferences },
): Promise<PreferencesAction> {
  try {
    const saved = await (options.save ?? savePreferences)(token, text);
    void Promise.resolve(options.onSaved()).catch(() => undefined);
    return { type: 'saved', text: saved.text };
  } catch (error) {
    return failed(error instanceof ApiError ? error : new ApiError(0, 'No se pudieron guardar las preferencias.'));
  }
}

type ViewProps = {
  state: PreferencesState;
  onChange: (text: string) => void;
  onSubmit: (event: FormEvent) => void;
};

export function PreferencesView({ state, onChange, onSubmit }: ViewProps) {
  if (state.status === 'hidden') return null;
  const busy = state.status === 'loading' || state.status === 'saving';
  // Counted in code points like the server, so a native maxLength (UTF-16 units) would disagree.
  const length = [...state.text].length;
  const tooLong = length > PREFERENCES_MAX_LENGTH;
  return <form className="prefs-panel" onSubmit={onSubmit} aria-labelledby="prefs-title">
    <h2 id="prefs-title">Tus preferencias</h2>
    <label htmlFor="prefs-text">¿Qué tipo de eventos te gustan?</label>
    <textarea id="prefs-text" name="text" disabled={busy} aria-invalid={tooLong}
      aria-describedby="prefs-counter" value={state.text} onChange={event => onChange(event.target.value)} />
    <p id="prefs-counter" className={tooLong ? 'prefs-counter prefs-error' : 'prefs-counter'}>
      {`${length} / ${PREFERENCES_MAX_LENGTH}`}{tooLong ? ` · Máximo ${PREFERENCES_MAX_LENGTH} caracteres` : ''}</p>
    <button className="btn btn-dark" type="submit" disabled={busy || tooLong}>{state.status === 'saving' ? 'Guardando…' : 'Guardar preferencias'}</button>
    {state.status === 'saved' && <p className="prefs-status prefs-ok" role="status">Preferencias guardadas.</p>}
    {state.status === 'error' && <p className="prefs-status prefs-error" role="alert">{`No se guardaron tus preferencias: ${state.error}`}</p>}
  </form>;
}

type Props = { token: string; onSaved: () => void; onSessionExpired?: () => void };

export function PreferencesPanel({ token, onSaved, onSessionExpired }: Props) {
  const [state, dispatch] = useReducer(reducePreferences, initialPreferencesState);
  useEffect(() => {
    const controller = new AbortController();
    void loadStoredPreferences(token, controller.signal).then(action => {
      if (controller.signal.aborted) return;
      dispatch(action);
      if (action.type === 'failed' && action.expired) onSessionExpired?.();
    }).catch(() => undefined);
    return () => controller.abort();
  }, [token, onSessionExpired]);

  async function submit(event: FormEvent) {
    event.preventDefault();
    dispatch({ type: 'saving' });
    const action = await submitPreferences(token, state.text, { onSaved });
    dispatch(action);
    if (action.type === 'failed' && action.expired) onSessionExpired?.();
  }

  return <PreferencesView state={state} onChange={text => dispatch({ type: 'edit', text })} onSubmit={event => void submit(event)} />;
}
