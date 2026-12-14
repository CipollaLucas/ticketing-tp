/**
 * The event chat's client (stage-ii-event-chat design D9, D16): one `POST /api/v1/me/chat` per
 * message, read as server-sent events. `EventSource` cannot send a POST with a bearer, so the body
 * is read with a `ReadableStream` reader and the frames are parsed here. Nothing of the
 * conversation is stored: the request is built from what the panel holds in memory.
 */
import { SESSION_EXPIRED_MESSAGE, apiUrl } from './coreApi';

/** The server's limits (design D9): characters of a message, earlier messages, shown events. */
export const CHAT_MAX_LENGTH = 500;
export const CHAT_MAX_HISTORY = 3;
export const CHAT_MAX_SHOWN = 50;

export type ChatEvent = { id: string; name: string; venue: string; start_at: string; end_at: string | null };
export type ChatDone = {
  events: ChatEvent[];
  degraded: boolean;
  fallback_reason: string | null;
  has_more: boolean;
  generated_at: string;
};
/** `token` appends answer text, `replace` swaps everything shown before it, `done` ends the turn. */
export type ChatFrame = { type: 'token'; text: string } | { type: 'replace'; text: string } | { type: 'done'; done: ChatDone };
/** `history` holds the customer's own earlier messages, oldest first: never an answer. */
export type ChatRequest = { message: string; history: string[]; shown_event_ids: string[] };

/**
 * What the panel has to do about a failure: unauthorized (401) shows the expired-session message;
 * forbidden (403) and unavailable (404, 503) hide the panel; rate_limited (429) says how long to
 * wait; interrupted (a stream without `done`), network, invalid and error offer a retry.
 */
export type ChatFailure =
  | 'unauthorized' | 'forbidden' | 'unavailable' | 'rate_limited' | 'interrupted' | 'network' | 'invalid' | 'error';

export class ChatError extends Error {
  constructor(
    public kind: ChatFailure, message: string, public status = 0, public retryAfterSeconds: number | null = null,
  ) { super(message); }
}

const INTERRUPTED_MESSAGE = 'La respuesta se cortó antes de terminar. Podés reintentar.';
const NETWORK_MESSAGE = 'No se pudo conectar con el servidor. Podés reintentar.';
const INVALID_MESSAGE = 'Recibimos una respuesta inválida. Podés reintentar.';
const ERROR_MESSAGE = 'No pudimos responder tu mensaje. Podés reintentar.';
const UNAVAILABLE_MESSAGE = 'El asistente no está disponible.';

/** Whole seconds of a `Retry-After` header; anything else (an HTTP date included) is unknown. */
export function retryAfterSeconds(header: string | null): number | null {
  const value = header?.trim() ?? '';
  return /^\d+$/.test(value) ? Number(value) : null;
}

export function rateLimitMessage(seconds: number | null): string {
  if (seconds === null) return 'Enviaste muchos mensajes seguidos. Probá de nuevo en unos minutos.';
  const minutes = Math.max(1, Math.ceil(seconds / 60));
  return `Enviaste muchos mensajes seguidos. Probá de nuevo en ${minutes} ${minutes === 1 ? 'minuto' : 'minutos'}.`;
}

export type SseMessage = { event: string; data: string };

/**
 * An incremental parser of `text/event-stream` (the WHATWG rules the server's frames need): lines
 * end in LF, CRLF or CR; `event:` names the message, `data:` lines are joined with LF; a blank
 * line dispatches it; comments, `id:` and `retry:` are ignored. Text is pushed as it is decoded,
 * so a frame (or a line, or a CRLF) split across reads is kept until it is complete. A frame the
 * stream ends without its blank line is never dispatched.
 */
export function createSseParser(): { push: (text: string) => SseMessage[] } {
  let buffer = '';
  let skipLineFeed = false;
  let event = '';
  let data: string[] | null = null;

  function line(text: string, out: SseMessage[]) {
    if (text === '') {
      if (data) out.push({ event: event || 'message', data: data.join('\n') });
      event = '';
      data = null;
      return;
    }
    if (text.startsWith(':')) return;
    const colon = text.indexOf(':');
    const field = colon < 0 ? text : text.slice(0, colon);
    let value = colon < 0 ? '' : text.slice(colon + 1);
    if (value.startsWith(' ')) value = value.slice(1);
    if (field === 'event') event = value;
    else if (field === 'data') (data ??= []).push(value);
  }

  return {
    push(text) {
      const out: SseMessage[] = [];
      buffer += text;
      let start = 0;
      for (let index = 0; index < buffer.length; index++) {
        const character = buffer[index];
        if (character === '\n' && skipLineFeed && index === start) {
          // The LF of a CRLF whose CR ended the previous line.
          skipLineFeed = false;
          start = index + 1;
          continue;
        }
        skipLineFeed = false;
        if (character !== '\n' && character !== '\r') continue;
        line(buffer.slice(start, index), out);
        skipLineFeed = character === '\r';
        start = index + 1;
      }
      buffer = buffer.slice(start);
      return out;
    },
  };
}

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const isObject = (value: unknown): value is Record<string, unknown> => !!value && typeof value === 'object';
const isString = (value: unknown): value is string => typeof value === 'string';

function asEvent(value: unknown): ChatEvent | null {
  if (!isObject(value) || !isString(value.id) || !UUID.test(value.id)) return null;
  const { id, name, venue, start_at, end_at } = value;
  if (!isString(name) || !isString(venue) || !isString(start_at) || !(end_at === null || isString(end_at))) return null;
  return { id, name, venue, start_at, end_at };
}

function asDone(value: unknown): ChatDone | null {
  if (!isObject(value) || !Array.isArray(value.events)) return null;
  const events = value.events.map(asEvent);
  const { degraded, fallback_reason, has_more, generated_at } = value;
  if (events.some(event => event === null) || typeof degraded !== 'boolean' || typeof has_more !== 'boolean'
    || !(fallback_reason === null || isString(fallback_reason)) || !isString(generated_at)) return null;
  return { events: events as ChatEvent[], degraded, fallback_reason, has_more, generated_at };
}

/** The frame of a message, null for a message the chat does not use; a bad shape is an error. */
export function chatFrame(message: SseMessage): ChatFrame | null {
  const { event } = message;
  if (event !== 'token' && event !== 'replace' && event !== 'done') return null;
  let data: unknown;
  try { data = JSON.parse(message.data); } catch { data = undefined; }
  if (event === 'done') {
    const done = asDone(data);
    if (done) return { type: 'done', done };
  } else if (isObject(data) && isString(data.text)) {
    return event === 'token' ? { type: 'token', text: data.text } : { type: 'replace', text: data.text };
  }
  throw new ChatError('invalid', INVALID_MESSAGE, 200);
}

function statusFailure(response: Response): ChatError {
  const { status } = response;
  if (status === 401) return new ChatError('unauthorized', SESSION_EXPIRED_MESSAGE, status);
  if (status === 403) return new ChatError('forbidden', UNAVAILABLE_MESSAGE, status);
  if (status === 404 || status === 503) return new ChatError('unavailable', UNAVAILABLE_MESSAGE, status);
  if (status === 429) {
    const seconds = retryAfterSeconds(response.headers.get('Retry-After'));
    return new ChatError('rate_limited', rateLimitMessage(seconds), status, seconds);
  }
  return new ChatError('error', ERROR_MESSAGE, status);
}

/** What the probe found: the route is there, the session expired, or the panel stays hidden. */
export type ChatProbe = 'available' | 'unauthorized' | 'hidden';

/**
 * Whether the chat route exists, asked without a message: one JSON POST of an empty object. The
 * service checks the feature flag (404) and the bearer's presence (401) and rejects the body
 * (422) before it asks Identity or counts a message (design D9), so the probe uses neither. 422
 * means the route is there; 404 (chat off, or an application without the route, such as Legacy),
 * 503, any other status and a failed connection hide the panel.
 */
export async function probeChat(token: string, signal?: AbortSignal): Promise<ChatProbe> {
  let response: Response;
  try {
    response = await fetch(apiUrl('/me/chat'), {
      method: 'POST',
      headers: { Accept: 'application/json', 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
      body: '{}',
      signal,
    });
  } catch (error) {
    if (signal?.aborted) throw error;
    return 'hidden';
  }
  void response.body?.cancel().catch(() => undefined);
  if (response.status === 422) return 'available';
  return response.status === 401 ? 'unauthorized' : 'hidden';
}

/**
 * Sends one message and reads its answer. Every frame goes to `onFrame` as it arrives; the promise
 * resolves with `done`, or rejects with a ChatError (an aborted request rejects with the abort).
 * `done` is the last frame: anything after it is ignored, and so is a connection lost after it.
 */
export async function streamChat(
  token: string, request: ChatRequest,
  options: { onFrame?: (frame: ChatFrame) => void; signal?: AbortSignal } = {},
): Promise<ChatDone> {
  const { signal } = options;
  let response: Response;
  try {
    response = await fetch(apiUrl('/me/chat'), {
      method: 'POST',
      headers: { Accept: 'text/event-stream', 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
      body: JSON.stringify(request),
      signal,
    });
  } catch (error) {
    if (signal?.aborted) throw error;
    throw new ChatError('network', NETWORK_MESSAGE);
  }
  if (!response.ok) {
    const failure = statusFailure(response);
    void response.body?.cancel().catch(() => undefined);
    throw failure;
  }
  const type = response.headers.get('Content-Type') ?? '';
  if (!response.body || !type.toLowerCase().startsWith('text/event-stream')) {
    void response.body?.cancel().catch(() => undefined);
    throw new ChatError('invalid', INVALID_MESSAGE, response.status);
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  const parser = createSseParser();
  let done: ChatDone | null = null;
  try {
    for (;;) {
      let chunk: ReadableStreamReadResult<Uint8Array>;
      try {
        chunk = await reader.read();
      } catch (error) {
        if (signal?.aborted) throw error;
        if (done) break;
        throw new ChatError('interrupted', INTERRUPTED_MESSAGE, response.status);
      }
      const text = chunk.done ? decoder.decode() : decoder.decode(chunk.value, { stream: true });
      for (const message of parser.push(text)) {
        if (done) break;
        const frame = chatFrame(message);
        if (!frame) continue;
        if (frame.type === 'done') done = frame.done;
        options.onFrame?.(frame);
      }
      if (chunk.done) break;
    }
  } catch (error) {
    void reader.cancel().catch(() => undefined);
    throw error;
  }
  if (!done) throw new ChatError('interrupted', INTERRUPTED_MESSAGE, response.status);
  return done;
}
