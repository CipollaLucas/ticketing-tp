import { afterEach, describe, expect, it, vi } from 'vitest';
import { SESSION_EXPIRED_MESSAGE } from './coreApi';
import {
  ChatError, createSseParser, probeChat, rateLimitMessage, retryAfterSeconds, streamChat, type ChatFrame,
} from './chatApi';

const encoder = new TextEncoder();
const JAZZ = '0b6f1c1e-6a4e-4c8f-9d0e-3f1a2b3c4d5e';
const TANGO = '7c9e6679-7425-40de-944b-e07fc1f90ae7';
const card = (id: string, name: string) => ({
  id, name, venue: 'Sala Los Cedros', start_at: '2027-05-15T23:00:00Z', end_at: null,
});
const doneData = (overrides: Record<string, unknown> = {}) => ({
  events: [card(JAZZ, 'Noche de jazz'), card(TANGO, 'Tango en el patio')], degraded: false,
  fallback_reason: null, has_more: true, generated_at: '2026-12-13T12:00:00Z', ...overrides,
});
const sse = (event: string, data: unknown) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`;

/** A body that hands out one chunk per read, then closes or fails like a dropped connection. */
function body(chunks: (string | Uint8Array)[], end: 'close' | 'error' = 'close'): ReadableStream<Uint8Array> {
  let next = 0;
  return new ReadableStream<Uint8Array>({
    pull(controller) {
      if (next < chunks.length) {
        const chunk = chunks[next++];
        controller.enqueue(typeof chunk === 'string' ? encoder.encode(chunk) : chunk);
      } else if (end === 'error') {
        controller.error(new TypeError('network error'));
      } else {
        controller.close();
      }
    },
  });
}
const streamResponse = (chunks: (string | Uint8Array)[], end: 'close' | 'error' = 'close') =>
  new Response(body(chunks, end), { status: 200, headers: { 'Content-Type': 'text/event-stream', 'Cache-Control': 'no-store' } });
const jsonResponse = (status: number, headers: Record<string, string> = {}) =>
  new Response(JSON.stringify({ detail: 'x' }), { status, headers: { 'Content-Type': 'application/json', ...headers } });
const request = { message: 'Busco jazz', history: [], shown_event_ids: [] };

async function collect(response: Response) {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(response));
  const frames: ChatFrame[] = [];
  const result = await streamChat('tok', request, { onFrame: frame => frames.push(frame) });
  return { frames, result };
}
async function failure(promise: Promise<unknown>): Promise<ChatError> {
  const error = await promise.then(() => null, (reason: unknown) => reason);
  expect(error).toBeInstanceOf(ChatError);
  return error as ChatError;
}
afterEach(() => vi.unstubAllGlobals());

describe('SSE frame parser', () => {
  const three = sse('token', { text: '¡Claro! ' }) + sse('replace', { text: 'Otra respuesta' }) + sse('done', doneData());
  const whole = createSseParser().push(three);

  it('reads event and data lines, one message per blank-line separated frame', () => {
    expect(whole.map(message => message.event)).toEqual(['token', 'replace', 'done']);
    expect(JSON.parse(whole[0].data)).toEqual({ text: '¡Claro! ' });
  });

  it('survives a frame split across reads at any position', () => {
    for (let cut = 0; cut <= three.length; cut++) {
      const parser = createSseParser();
      expect([...parser.push(three.slice(0, cut)), ...parser.push(three.slice(cut))]).toEqual(whole);
    }
    const parser = createSseParser();
    expect([...three].flatMap(character => parser.push(character))).toEqual(whole);
  });

  it('dispatches nothing until the blank line that ends the frame arrives', () => {
    const parser = createSseParser();
    expect(parser.push('event: token\ndata: {"text":"a"}\n')).toEqual([]);
    expect(parser.push('\n')).toEqual([{ event: 'token', data: '{"text":"a"}' }]);
  });

  it('accepts CRLF and CR line ends, also when a CR ends one read and its LF starts the next', () => {
    const parser = createSseParser();
    expect(parser.push('event: token\r')).toEqual([]);
    expect(parser.push('\ndata: {"text":"a"}\r\n\r')).toEqual([{ event: 'token', data: '{"text":"a"}' }]);
    expect(parser.push('\nevent: token\rdata: {"text":"b"}\r\r')).toEqual([{ event: 'token', data: '{"text":"b"}' }]);
  });

  it('ignores comments, id and retry fields, joins data lines and defaults the event name', () => {
    const parser = createSseParser();
    expect(parser.push(': keep-alive\nid: 7\nretry: 10\nevent:token\ndata:{"text":\ndata: "x"}\n\ndata: y\n\n')).toEqual([
      { event: 'token', data: '{"text":\n"x"}' },
      { event: 'message', data: 'y' },
    ]);
    expect(parser.push(': only a comment\n\n')).toEqual([]);
  });
});

describe('streamChat', () => {
  it('asks for a stream with the bearer and sends message, history and shown events as JSON', async () => {
    const fetcher = vi.fn().mockResolvedValue(streamResponse([sse('done', doneData())]));
    vi.stubGlobal('fetch', fetcher);
    await streamChat('tok', { message: 'Busco jazz', history: ['Hola'], shown_event_ids: [JAZZ] });
    const [url, init] = fetcher.mock.calls[0] as [string, RequestInit & { headers: Record<string, string> }];
    expect(url).toBe('/api/v1/me/chat');
    expect(init.method).toBe('POST');
    expect(init.headers.Accept).toBe('text/event-stream');
    expect(init.headers.Authorization).toBe('Bearer tok');
    expect(init.headers['Content-Type']).toBe('application/json');
    expect(JSON.parse(init.body as string)).toEqual({ message: 'Busco jazz', history: ['Hola'], shown_event_ids: [JAZZ] });
  });

  it('hands every token, then done, to the caller in order and resolves with done', async () => {
    const { frames, result } = await collect(streamResponse([
      sse('token', { text: 'Te ' }), sse('token', { text: 'recomiendo ' }), sse('token', { text: 'jazz.' }), sse('done', doneData()),
    ]));
    expect(frames.map(frame => frame.type)).toEqual(['token', 'token', 'token', 'done']);
    expect(frames.slice(0, 3).map(frame => frame.type !== 'done' && frame.text).join('')).toBe('Te recomiendo jazz.');
    expect(result.events.map(event => event.id)).toEqual([JAZZ, TANGO]);
    expect(result).toEqual(doneData());
  });

  it('keeps the order of frames that arrive in one read: done stays last', async () => {
    const { frames } = await collect(streamResponse([
      sse('token', { text: 'Te ' }) + sse('token', { text: 'recomiendo.' }) + sse('done', doneData()),
    ]));
    expect(frames.map(frame => frame.type)).toEqual(['token', 'token', 'done']);
  });

  it('reads frames split across reads, a multi-byte character included', async () => {
    const text = sse('token', { text: '¡Claro! 🎷 jazz' }) + sse('done', doneData());
    const bytes = encoder.encode(text);
    const emoji = bytes.indexOf(0xf0);
    const chunks = [bytes.slice(0, 5), bytes.slice(5, emoji + 2), bytes.slice(emoji + 2, emoji + 3), bytes.slice(emoji + 3)];
    const { frames } = await collect(streamResponse(chunks));
    expect(frames[0]).toEqual({ type: 'token', text: '¡Claro! 🎷 jazz' });
    expect(frames[1].type).toBe('done');
  });

  it('passes a replace on, and ignores unknown events and anything after done', async () => {
    const { frames } = await collect(streamResponse([
      sse('token', { text: 'Hola ' }), sse('ping', {}), sse('replace', { text: 'Fijo' }), sse('done', doneData({ degraded: true, fallback_reason: 'invalid_output' })),
      sse('token', { text: 'tarde' }),
    ]));
    expect(frames.map(frame => frame.type)).toEqual(['token', 'replace', 'done']);
    expect(frames[1]).toEqual({ type: 'replace', text: 'Fijo' });
  });

  it('keeps an end_at and keeps only the card fields of an event', async () => {
    const event = { ...card(JAZZ, 'Noche de jazz'), end_at: '2027-05-16T02:00:00Z', owner_id: 'x' };
    const { result } = await collect(streamResponse([sse('done', doneData({ events: [event] }))]));
    expect(result.events).toEqual([{ id: JAZZ, name: 'Noche de jazz', venue: 'Sala Los Cedros', start_at: '2027-05-15T23:00:00Z', end_at: '2027-05-16T02:00:00Z' }]);
  });

  it('a stream that ends without done is an interrupted answer, after the text it carried', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(streamResponse([sse('token', { text: 'Te recomiendo ' })])));
    const frames: ChatFrame[] = [];
    const error = await failure(streamChat('tok', request, { onFrame: frame => frames.push(frame) }));
    expect(error.kind).toBe('interrupted');
    expect(error.message).toMatch(/reintentar/i);
    expect(frames).toEqual([{ type: 'token', text: 'Te recomiendo ' }]);
  });

  it('a done frame without its closing blank line was not received', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(streamResponse([`event: done\ndata: ${JSON.stringify(doneData())}\n`])));
    expect((await failure(streamChat('tok', request))).kind).toBe('interrupted');
  });

  it('a connection dropped in the middle of the stream is an interrupted answer', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(streamResponse([sse('token', { text: 'Te ' })], 'error')));
    expect((await failure(streamChat('tok', request))).kind).toBe('interrupted');
  });

  it('a connection dropped after done keeps the answer', async () => {
    const { result } = await collect(streamResponse([sse('token', { text: 'Hola.' }), sse('done', doneData())], 'error'));
    expect(result.has_more).toBe(true);
  });

  it.each([
    ['a token without text', sse('token', { value: 'x' })],
    ['a replace whose text is not a string', sse('replace', { text: 3 })],
    ['data that is not JSON', 'event: token\ndata: {nope\n\n'],
    ['done without has_more', sse('done', { ...doneData(), has_more: undefined })],
    ['done whose events are not a list', sse('done', doneData({ events: {} }))],
    ['done with an event id that is not a UUID', sse('done', doneData({ events: [card('e1', 'Jazz')] }))],
    ['done with an event without a name', sse('done', doneData({ events: [{ ...card(JAZZ, 'x'), name: undefined }] }))],
    ['done with a numeric fallback reason', sse('done', doneData({ fallback_reason: 3 }))],
    ['done with a string degraded flag', sse('done', doneData({ degraded: 'false' }))],
  ])('rejects %s as an invalid answer', async (_, frame) => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(streamResponse([frame, sse('done', doneData())])));
    expect((await failure(streamChat('tok', request))).kind).toBe('invalid');
  });

  it('a 200 that is not an event stream is an invalid answer', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({ answer: 'x' }), { status: 200, headers: { 'Content-Type': 'application/json' } })));
    expect((await failure(streamChat('tok', request))).kind).toBe('invalid');
  });

  it('maps 401 to the expired session, 403 to forbidden, and 404 or 503 to unavailable', async () => {
    const cases: [number, ChatError['kind']][] = [[401, 'unauthorized'], [403, 'forbidden'], [404, 'unavailable'], [503, 'unavailable']];
    for (const [status, kind] of cases) {
      vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse(status)));
      const error = await failure(streamChat('tok', request));
      expect([error.kind, error.status]).toEqual([kind, status]);
    }
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse(401)));
    expect((await failure(streamChat('tok', request))).message).toBe(SESSION_EXPIRED_MESSAGE);
  });

  it('maps 429 to the minutes to wait from Retry-After', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse(429, { 'Retry-After': '300' })));
    const error = await failure(streamChat('tok', request));
    expect([error.kind, error.retryAfterSeconds]).toEqual(['rate_limited', 300]);
    expect(error.message).toBe('Enviaste muchos mensajes seguidos. Probá de nuevo en 5 minutos.');
  });

  it('maps other statuses to an error with retry, and a failed connection to a network error', async () => {
    for (const status of [422, 500, 502, 504]) {
      vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse(status)));
      const error = await failure(streamChat('tok', request));
      expect([error.kind, error.status]).toEqual(['error', status]);
      expect(error.message).toMatch(/reintentar/i);
    }
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')));
    const error = await failure(streamChat('tok', request));
    expect(error.kind).toBe('network');
    expect(error.message).toMatch(/reintentar/i);
  });

  it('an aborted request rejects with the abort itself, before or during the stream', async () => {
    const aborts = (signal: AbortSignal) => new Promise<never>((_, reject) =>
      signal.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError'))));
    vi.stubGlobal('fetch', vi.fn((_: string, init: RequestInit) => aborts(init.signal as AbortSignal)));
    const before = new AbortController();
    const pending = streamChat('tok', request, { signal: before.signal });
    before.abort();
    await expect(pending).rejects.toMatchObject({ name: 'AbortError' });

    const during = new AbortController();
    const endless = new ReadableStream<Uint8Array>({
      start(controller) { controller.enqueue(encoder.encode(sse('token', { text: 'Te ' }))); },
      pull() { return aborts(during.signal); },
    });
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(endless, { headers: { 'Content-Type': 'text/event-stream' } })));
    const reading = streamChat('tok', request, { signal: during.signal, onFrame: () => during.abort() });
    await expect(reading).rejects.toMatchObject({ name: 'AbortError' });
  });
});

describe('probeChat (is the chat route there, without a message?)', () => {
  it('sends one JSON POST with an empty object and the bearer, not a stream', async () => {
    const fetcher = vi.fn().mockResolvedValue(jsonResponse(422));
    vi.stubGlobal('fetch', fetcher);
    expect(await probeChat('tok')).toBe('available');
    const [url, init] = fetcher.mock.calls[0] as [string, RequestInit & { headers: Record<string, string> }];
    expect(url).toBe('/api/v1/me/chat');
    expect(init.method).toBe('POST');
    expect(init.body).toBe('{}');
    expect(init.headers).toEqual({ Accept: 'application/json', 'Content-Type': 'application/json', Authorization: 'Bearer tok' });
  });

  it('422 means the route exists; 401 is the expired session; 404, 503 and anything else hide the panel', async () => {
    const cases: [Response, string][] = [
      [jsonResponse(422), 'available'],
      [jsonResponse(401), 'unauthorized'],
      [jsonResponse(404), 'hidden'],
      [new Response('<html><body>Not Found</body></html>', { status: 404, headers: { 'Content-Type': 'text/html' } }), 'hidden'],
      [jsonResponse(503), 'hidden'],
      [jsonResponse(500), 'hidden'],
      [jsonResponse(403), 'hidden'],
      [new Response('{}', { status: 200, headers: { 'Content-Type': 'application/json' } }), 'hidden'],
    ];
    for (const [response, expected] of cases) {
      vi.stubGlobal('fetch', vi.fn().mockResolvedValue(response));
      expect([response.status, await probeChat('tok')]).toEqual([response.status, expected]);
    }
  });

  it('a failed connection hides the panel; an aborted probe rejects with the abort', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')));
    expect(await probeChat('tok')).toBe('hidden');
    vi.stubGlobal('fetch', vi.fn((_: string, init: RequestInit) => new Promise<never>((__, reject) =>
      init.signal?.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError'))))));
    const controller = new AbortController();
    const pending = probeChat('tok', controller.signal);
    controller.abort();
    await expect(pending).rejects.toMatchObject({ name: 'AbortError' });
  });
});

describe('the wait after too many messages', () => {
  it('reads Retry-After as whole seconds and nothing else', () => {
    expect(retryAfterSeconds('300')).toBe(300);
    expect(retryAfterSeconds(' 42 ')).toBe(42);
    for (const value of [null, '', 'abc', '-5', '1.5', 'Wed, 21 Oct 2026 07:28:00 GMT']) expect(retryAfterSeconds(value)).toBeNull();
  });

  it('says in Spanish how many minutes to wait, rounded up', () => {
    expect(rateLimitMessage(300)).toBe('Enviaste muchos mensajes seguidos. Probá de nuevo en 5 minutos.');
    expect(rateLimitMessage(301)).toContain('en 6 minutos');
    expect(rateLimitMessage(60)).toContain('en 1 minuto.');
    expect(rateLimitMessage(1)).toContain('en 1 minuto.');
    expect(rateLimitMessage(0)).toContain('en 1 minuto.');
    expect(rateLimitMessage(null)).toBe('Enviaste muchos mensajes seguidos. Probá de nuevo en unos minutos.');
  });
});
