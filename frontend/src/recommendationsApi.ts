/** Customer recommendations and preferences (Stage II). Reuses the Stage I fetch wrapper. */
import { ApiError, SESSION_EXPIRED_MESSAGE, api } from './coreApi';

export type RecommendationEvent = {
  id: string; name: string; venue: string; start_at: string; end_at: string | null; owner_id?: string | null;
};
export type RecommendationReason = { kind: string; event_id?: string; event_name?: string; terms?: string[] };
export type RecommendationItem = { event: RecommendationEvent; score: number; reasons: RecommendationReason[] };
export type Recommendations = {
  items: RecommendationItem[];
  strategy: string;
  degraded: boolean;
  signals: Record<string, string>;
  generated_at: string;
};
export type Preferences = { text: string; updated_at: string | null };

/**
 * What the screen has to do about a failure:
 * unauthorized (401) shows the expired-session message; unavailable (404, 503) and forbidden (403)
 * hide the carousel; network, error and invalid are reported as an error with a retry.
 */
export type RecommendationsFailure = 'unauthorized' | 'forbidden' | 'unavailable' | 'network' | 'error' | 'invalid';

export class RecommendationsError extends Error {
  constructor(public kind: RecommendationsFailure, message: string, public status = 0) { super(message); }
}

const isObject = (value: unknown): value is Record<string, unknown> => !!value && typeof value === 'object';
const isString = (value: unknown): value is string => typeof value === 'string';

function isReason(value: unknown): value is RecommendationReason {
  return isObject(value) && isString(value.kind)
    && (value.terms === undefined || (Array.isArray(value.terms) && value.terms.every(isString)));
}

function isItem(value: unknown): value is RecommendationItem {
  if (!isObject(value) || !isObject(value.event)) return false;
  const event = value.event;
  return isString(event.id) && isString(event.name) && isString(event.venue) && isString(event.start_at)
    && typeof value.score === 'number' && Array.isArray(value.reasons) && value.reasons.every(isReason);
}

function isRecommendations(value: unknown): value is Recommendations {
  return isObject(value) && Array.isArray(value.items) && value.items.every(isItem)
    && isString(value.strategy) && typeof value.degraded === 'boolean'
    && isObject(value.signals) && Object.values(value.signals).every(isString);
}

function failure(error: unknown): RecommendationsError {
  if (!(error instanceof ApiError)) throw error;
  const { status, message } = error;
  if (status === 0) return new RecommendationsError('network', message);
  if (status === 401) return new RecommendationsError('unauthorized', SESSION_EXPIRED_MESSAGE, status);
  if (status === 403) return new RecommendationsError('forbidden', message, status);
  if (status === 404 || status === 503) return new RecommendationsError('unavailable', message, status);
  return new RecommendationsError('error', message, status);
}

/**
 * The route answers `private, no-cache` with a strong ETag, so the browser revalidates with
 * If-None-Match by itself and hands this code a 200; no ETag is tracked here.
 */
export async function fetchRecommendations(
  token: string, options: { limit?: number; signal?: AbortSignal } = {},
): Promise<Recommendations> {
  const query = options.limit === undefined ? '' : `?limit=${options.limit}`;
  let data: unknown;
  try {
    data = (await api<unknown>(`/me/recommendations${query}`, { token, signal: options.signal })).data;
  } catch (error) { throw failure(error); }
  if (!isRecommendations(data)) throw new RecommendationsError('invalid', 'Respuesta de recomendaciones inválida.');
  return data;
}

/** The signals the server reports as `unavailable` (`disabled` is a configuration choice). */
export function unavailableSignals(result: Pick<Recommendations, 'signals'>): string[] {
  return Object.entries(result.signals).filter(([, status]) => status === 'unavailable').map(([name]) => name);
}

function asPreferences(data: unknown): Preferences {
  if (!isObject(data) || !isString(data.text)) throw new RecommendationsError('invalid', 'Respuesta de preferencias inválida.');
  return { text: data.text, updated_at: isString(data.updated_at) ? data.updated_at : null };
}

export async function fetchPreferences(token: string, signal?: AbortSignal): Promise<Preferences> {
  return asPreferences((await api<unknown>('/me/preferences', { token, signal })).data);
}

/** Rejects with an ApiError (status 422 carries the server's detail). */
export async function savePreferences(token: string, text: string): Promise<Preferences> {
  return asPreferences((await api<unknown>('/me/preferences', { method: 'PUT', token, body: { text } })).data);
}
