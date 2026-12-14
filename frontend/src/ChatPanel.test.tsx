import { createElement, isValidElement, type ReactElement, type ReactNode } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { afterEach, describe, expect, it, vi } from 'vitest';
import chatApiSource from './chatApi.ts?raw';
import chatPanelSource from './ChatPanel.tsx?raw';
import { SESSION_EXPIRED_MESSAGE } from './coreApi';
import { formatEventDate } from './eventApi';
import {
  ChatPanel, ChatView, DEGRADED_NOTICE, chatViewHandlers, createChatController, earlierMessages,
  handleChatFieldKeyDown, handleChatPanelKeyDown, initialChatState, reduceChat, rememberShown,
  type ChatController, type ChatState,
} from './ChatPanel';
import RecommendationsSection from './RecommendationsSection';

const encoder = new TextEncoder();
const id = (n: number) => `00000000-0000-4000-8000-${String(n).padStart(12, '0')}`;
const event = (n: number) => ({ id: id(n), name: `Evento ${n}`, venue: `Sala ${n}`, start_at: `2027-05-${10 + n}T23:00:00Z`, end_at: null });
const done = (events: number[], overrides: Record<string, unknown> = {}) => ({
  events: events.map(event), degraded: false, fallback_reason: null, has_more: true,
  generated_at: '2026-12-13T12:00:00Z', ...overrides,
});
const FALLBACK = 'No pude preparar una respuesta automática en este momento. Estos son eventos próximos que podrían interesarte:';
const sse = (name: string, data: unknown) => `event: ${name}\ndata: ${JSON.stringify(data)}\n\n`;
const token = (text: string) => sse('token', { text });

/** An SSE body, one frame per read; `gate` holds the frames after `held` until it resolves. */
function streamResponse(frames: string[], options: { held?: number; gate?: Promise<void> } = {}) {
  let next = 0;
  const body = new ReadableStream<Uint8Array>({
    async pull(controller) {
      if (next === options.held) await options.gate;
      if (next < frames.length) controller.enqueue(encoder.encode(frames[next++]));
      else controller.close();
    },
  });
  return new Response(body, { status: 200, headers: { 'Content-Type': 'text/event-stream' } });
}
const statusResponse = (status: number, headers: Record<string, string> = {}) =>
  new Response(JSON.stringify({ detail: 'x' }), { status, headers: { 'Content-Type': 'application/json', ...headers } });
/** A fetch that answers each call with the next response factory (Response bodies are single-use). */
function server(...answers: (() => Response)[]) {
  const fetcher = vi.fn<(url: string, init: RequestInit) => Promise<Response>>(async () => {
    const answer = answers.shift();
    if (!answer) throw new Error('unexpected request');
    return answer();
  });
  vi.stubGlobal('fetch', fetcher);
  return fetcher;
}
const bodies = (fetcher: ReturnType<typeof server>) =>
  fetcher.mock.calls.map(([, init]) => JSON.parse(init.body as string) as { message: string; history: string[]; shown_event_ids: string[] });
function deferred() {
  let resolve: () => void = () => undefined;
  const promise = new Promise<void>(done => { resolve = done; });
  return { promise, resolve };
}

const noop = () => undefined;
function wiring(controller: ChatController, onOpenEvent: (eventId: string) => void = noop) {
  const focus = { toggle: vi.fn(), field: vi.fn(), opening: vi.fn() };
  const handlers = chatViewHandlers(controller, {
    onOpenEvent, focusToggle: focus.toggle, focusField: focus.field, onOpening: focus.opening,
  });
  return { focus, handlers };
}
const view = (state: ChatState, handlers = wiring(createChatController({ token: 'tok' })).handlers) =>
  createElement(ChatView, { state, ...handlers });
const markup = (controller: ChatController) => renderToStaticMarkup(view(controller.getState(), wiring(controller).handlers));
/** Every element ChatView returns: it renders only DOM elements and fragments, so the tree is complete. */
function elements(node: ReactNode): ReactElement<Record<string, unknown>>[] {
  if (Array.isArray(node)) return node.flatMap(elements);
  if (!isValidElement(node)) return [];
  const element = node as ReactElement<Record<string, unknown>>;
  return [element, ...elements(element.props.children as ReactNode)];
}
function text(node: ReactNode): string {
  if (typeof node === 'string' || typeof node === 'number') return String(node);
  if (Array.isArray(node)) return node.map(text).join('');
  return isValidElement(node) ? text((node.props as { children?: ReactNode }).children) : '';
}
const tree = (controller: ChatController, onOpenEvent: (eventId: string) => void = noop) =>
  ChatView({ state: controller.getState(), ...wiring(controller, onOpenEvent).handlers });
const buttons = (node: ReactNode, label: string) => elements(node).filter(element => element.type === 'button' && text(element) === label);
const logOf = (html: string) => /<ol[^>]*role="log"[^>]*>(.*?)<\/ol>/s.exec(html)?.[1] ?? '';
const key = (name: string, extra: { shiftKey?: boolean; isComposing?: boolean } = {}) => {
  const preventDefault = vi.fn();
  return { event: { key: name, shiftKey: extra.shiftKey ?? false, nativeEvent: { isComposing: extra.isComposing ?? false }, preventDefault }, preventDefault };
};
/** A session's controller after its probe found the route (a fake probe: no request). */
async function ready(options: Partial<Parameters<typeof createChatController>[0]> = {}) {
  const controller = createChatController({ token: 'tok', probe: async () => 'available', ...options });
  await controller.probe();
  return controller;
}
const available: ChatState = { ...initialChatState, availability: 'available' };
async function ask(controller: ChatController, message: string) {
  controller.edit(message);
  await controller.send();
}
afterEach(() => vi.unstubAllGlobals());

const NOT_FOUND_JSON = () => statusResponse(404);
const NOT_FOUND_LEGACY = () => new Response('<html><body><h1>Not Found</h1></body></html>', { status: 404, headers: { 'Content-Type': 'text/html' } });
const section = (controller: ChatController) => renderToStaticMarkup(createElement(RecommendationsSection, {
  token: 'tok', role: 'customer', onOpenEvent: noop, onSessionExpired: noop, chat: controller,
}));

describe('The panel appears only once the chat route is known to exist (one probe per session)', () => {
  it.each([
    ['a 404 from Recommendations (chat off)', NOT_FOUND_JSON],
    ['a Legacy-style 404 (no such route)', NOT_FOUND_LEGACY],
  ])('Scenario: Chat not available (%s: no button or panel on the first catalog view; the catalog and the carousel keep working)', async (_, notFound) => {
    const gate = deferred();
    const fetcher = vi.fn<(url: string, init: RequestInit) => Promise<Response>>(async () => { await gate.promise; return notFound(); });
    vi.stubGlobal('fetch', fetcher);
    const controller = createChatController({ token: 'tok' });
    const probing = controller.probe();
    // Not shown while the probe is pending, so it never flashes.
    expect(controller.getState().availability).toBe('pending');
    expect(section(controller)).not.toContain('Asistente de eventos');
    gate.resolve();
    await probing;
    expect(controller.getState().availability).toBe('hidden');
    const page = renderToStaticMarkup(createElement('main', null,
      createElement(RecommendationsSection, { token: 'tok', role: 'customer', onOpenEvent: noop, onSessionExpired: noop, chat: controller }),
      createElement('p', null, 'Catálogo')));
    expect(page).toContain('Recomendado para vos');
    expect(page).toContain('Tus preferencias');
    expect(page).toContain('<p>Catálogo</p>');
    expect(page).not.toContain('Asistente de eventos');
    expect(page).not.toContain('chat-panel');
    // The probe is a JSON POST of an empty object, never a stream, and only one is sent.
    expect(fetcher).toHaveBeenCalledTimes(1);
    const [url, init] = fetcher.mock.calls[0];
    expect(url).toBe('/api/v1/me/chat');
    expect(init.body).toBe('{}');
    expect((init.headers as Record<string, string>).Accept).toBe('application/json');
    // Hidden for the session: nothing opens it, sends or probes again.
    controller.toggle();
    await ask(controller, 'Busco jazz');
    await controller.probe();
    expect(fetcher).toHaveBeenCalledTimes(1);
  });

  it('a 422 to the probe means the route exists: the button is shown', async () => {
    const gate = deferred();
    vi.stubGlobal('fetch', vi.fn(async () => { await gate.promise; return statusResponse(422); }));
    const controller = createChatController({ token: 'tok' });
    const probing = controller.probe();
    expect(section(controller)).not.toContain('Asistente de eventos');
    gate.resolve();
    await probing;
    expect(controller.getState().availability).toBe('available');
    expect(section(controller)).toContain('Asistente de eventos');
  });

  it.each([
    ['a 503', () => Promise.resolve(statusResponse(503))],
    ['a failed connection', () => Promise.reject(new TypeError('Failed to fetch'))],
    ['a 500', () => Promise.resolve(statusResponse(500))],
    ['a 200', () => Promise.resolve(new Response('{}', { status: 200, headers: { 'Content-Type': 'application/json' } }))],
  ])('%s to the probe hides the button for the session', async (_, answer) => {
    vi.stubGlobal('fetch', vi.fn(answer));
    const controller = createChatController({ token: 'tok' });
    await controller.probe();
    expect(controller.getState().availability).toBe('hidden');
    expect(section(controller)).not.toContain('Asistente de eventos');
  });

  it('a 401 to the probe goes through the expired-session handling', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => statusResponse(401)));
    const onSessionExpired = vi.fn();
    const controller = createChatController({ token: 'tok', onSessionExpired });
    await controller.probe();
    expect(onSessionExpired).toHaveBeenCalledTimes(1);
    expect(markup(controller)).toContain(SESSION_EXPIRED_MESSAGE);
    expect(markup(controller)).not.toContain('Asistente de eventos');
  });

  it('sends the probe once per session, not per view or per mount', async () => {
    const fetcher = vi.fn(async () => statusResponse(422));
    vi.stubGlobal('fetch', fetcher);
    const session = createChatController({ token: 'tok' });
    // Every mount of the panel (StrictMode mounts twice; each catalog view mounts again) asks.
    await Promise.all([session.probe(), session.probe()]);
    await session.probe();
    expect(fetcher).toHaveBeenCalledTimes(1);
    // A new session (a new controller) probes again.
    await createChatController({ token: 'other' }).probe();
    expect(fetcher).toHaveBeenCalledTimes(2);
  });

  it('logout aborts a pending probe, and no button appears', async () => {
    let signal: AbortSignal | undefined;
    vi.stubGlobal('fetch', vi.fn((_: string, init: RequestInit) => {
      signal = init.signal ?? undefined;
      return new Promise<Response>((__, reject) => signal?.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError'))));
    }));
    const controller = createChatController({ token: 'tok' });
    const probing = controller.probe();
    controller.dispose();
    await probing;
    expect(signal?.aborted).toBe(true);
    expect(controller.getState().availability).toBe('pending');
    expect(section(controller)).not.toContain('Asistente de eventos');
  });
});

describe('Customers can ask for events in a side panel', () => {
  it('Scenario: Keyboard only (open, type, Enter sends, focus stays in the field, Escape closes and returns focus)', async () => {
    const gate = deferred();
    const fetcher = server(() => streamResponse([sse('replace', { text: FALLBACK }), sse('done', done([1, 2], { degraded: true, fallback_reason: 'disabled' }))], { held: 1, gate: gate.promise }));
    const controller = await ready();
    const { focus, handlers } = wiring(controller);
    const closed = renderToStaticMarkup(view(controller.getState(), handlers));
    expect(closed).toMatch(/<button[^>]*aria-expanded="false"[^>]*aria-controls="chat-panel"[^>]*>Asistente de eventos<\/button>/);
    expect(closed).toMatch(/<aside[^>]*id="chat-panel"[^>]*hidden=""/);

    handlers.onToggle();
    expect(focus.opening).toHaveBeenCalledTimes(1);
    const open = renderToStaticMarkup(view(controller.getState(), handlers));
    expect(open).toContain('aria-expanded="true"');
    expect(open).not.toMatch(/<aside[^>]*hidden/);

    handlers.onDraft('Busco jazz');
    const enter = key('Enter');
    handlers.onFieldKeyDown(enter.event);
    expect(enter.preventDefault).toHaveBeenCalled();
    expect(focus.field).toHaveBeenCalled();
    await vi.waitFor(() => expect(controller.getState().turns[0]?.text).toBe(FALLBACK));
    expect(bodies(fetcher)).toEqual([{ message: 'Busco jazz', history: [], shown_event_ids: [] }]);
    // While the answer arrives the field stays enabled (a disabled field would drop the focus).
    const arriving = renderToStaticMarkup(view(controller.getState(), handlers));
    expect(controller.getState().turns[0].status).toBe('streaming');
    expect(arriving).toMatch(/<textarea(?![^>]*disabled)[^>]*id="chat-message"/);
    expect(arriving).toMatch(/<button[^>]*type="submit"[^>]*disabled/);
    gate.resolve();
    await vi.waitFor(() => expect(controller.getState().turns[0].status).toBe('done'));

    const escape = key('Escape');
    handlers.onPanelKeyDown(escape.event);
    expect(escape.preventDefault).toHaveBeenCalled();
    expect(focus.toggle).toHaveBeenCalledTimes(1);
    expect(controller.getState().open).toBe(false);
    expect(renderToStaticMarkup(view(controller.getState(), handlers))).toContain('aria-expanded="false"');
    // Other keys do nothing.
    const other = key('a');
    handlers.onPanelKeyDown(other.event);
    handlers.onFieldKeyDown(other.event);
    expect(other.preventDefault).not.toHaveBeenCalled();
  });

  it('Enter sends only a complete message; Shift+Enter and an IME composition write in the field', () => {
    const send = vi.fn();
    for (const extra of [{ shiftKey: true }, { isComposing: true }]) {
      const pressed = key('Enter', extra);
      handleChatFieldKeyDown(pressed.event, send);
      expect(pressed.preventDefault).not.toHaveBeenCalled();
    }
    expect(send).not.toHaveBeenCalled();
    const close = vi.fn();
    handleChatPanelKeyDown(key('Escape', { isComposing: true }).event, close);
    expect(close).not.toHaveBeenCalled();
    handleChatPanelKeyDown(key('Escape').event, close);
    expect(close).toHaveBeenCalledTimes(1);
  });

  it('shows a labelled field of at most 500 characters, counted like the server', async () => {
    const fetcher = server();
    const controller = await ready();
    controller.toggle();
    let html = markup(controller);
    expect(html).toMatch(/<label[^>]*for="chat-message"[^>]*>Tu mensaje<\/label>/);
    expect(html).toMatch(/<textarea[^>]*aria-describedby="chat-counter chat-hint"/);
    expect(html).toContain('0 / 500');
    expect(html).toMatch(/<button[^>]*type="submit"[^>]*disabled/);

    controller.edit('a'.repeat(501));
    html = markup(controller);
    expect(html).toContain('501 / 500 · Máximo 500 caracteres');
    expect(html).toContain('aria-invalid="true"');
    expect(html).toMatch(/<button[^>]*type="submit"[^>]*disabled/);
    await controller.send();
    controller.edit('   \n ');
    await controller.send();
    expect(fetcher).not.toHaveBeenCalled();
    expect(controller.getState().turns).toEqual([]);

    // 300 emoji are 600 UTF-16 units but 300 characters for the server.
    controller.edit('🎷'.repeat(300));
    html = markup(controller);
    expect(html).toContain('300 / 500');
    expect(html).toContain('aria-invalid="false"');
    expect(html).not.toMatch(/<button[^>]*type="submit"[^>]*disabled/);
  });

  it.each([404, 503])('a first %i on a message hides the button and the panel for the session; the catalog and the carousel keep working', async status => {
    const fetcher = server(() => statusResponse(status));
    const controller = await ready();
    controller.toggle();
    await ask(controller, 'Busco jazz');
    expect(controller.getState().availability).toBe('hidden');
    expect(markup(controller)).toBe('');
    const page = renderToStaticMarkup(createElement('main', null,
      createElement(RecommendationsSection, { token: 'tok', role: 'customer', onOpenEvent: noop, onSessionExpired: noop, chat: controller }),
      createElement('p', null, 'Catálogo')));
    expect(page).toContain('Recomendado para vos');
    expect(page).toContain('Tus preferencias');
    expect(page).toContain('<p>Catálogo</p>');
    expect(page).not.toContain('Asistente de eventos');
    expect(page).not.toContain('chat-panel');
    // Hidden for the session: nothing opens it or sends again.
    controller.toggle();
    await ask(controller, 'Otra vez');
    expect(fetcher).toHaveBeenCalledTimes(1);
  });

  it('hides the panel after a 403 too', async () => {
    server(() => statusResponse(403));
    const controller = await ready();
    await ask(controller, 'Busco jazz');
    expect(markup(controller)).toBe('');
  });

  it('Scenario: Session expired during a chat (the existing expired-session message)', async () => {
    server(() => statusResponse(401));
    const onSessionExpired = vi.fn();
    const controller = await ready({ onSessionExpired });
    controller.toggle();
    await ask(controller, 'Busco jazz');
    expect(onSessionExpired).toHaveBeenCalledTimes(1);
    const html = markup(controller);
    expect(html).toContain(SESSION_EXPIRED_MESSAGE);
    expect(html).toContain('role="alert"');
    expect(html).not.toContain('<textarea');
  });

  it('Scenario: Too many messages (minutes to wait in Spanish; the conversation is kept)', async () => {
    const fetcher = server(
      () => streamResponse([token('Te recomiendo jazz.'), sse('done', done([1], { has_more: false }))]),
      () => statusResponse(429, { 'Retry-After': '300' }),
    );
    const controller = await ready();
    controller.toggle();
    await ask(controller, 'Busco jazz');
    await ask(controller, 'Y teatro?');
    expect(fetcher).toHaveBeenCalledTimes(2);
    const state = controller.getState();
    expect(state.availability).toBe('available');
    expect(state.turns.map(turn => turn.label)).toEqual(['Busco jazz']);
    // The rejected message goes back to the field, so nothing typed is lost.
    expect(state.draft).toBe('Y teatro?');
    const html = markup(controller);
    expect(html).toContain('Enviaste muchos mensajes seguidos. Probá de nuevo en 5 minutos.');
    expect(html).toMatch(/<p[^>]*role="alert"[^>]*>Enviaste muchos mensajes/);
    expect(html).toContain('Te recomiendo jazz.');
    expect(html).toContain('Evento 1');
  });

  it('Scenario: Not a customer in the chat (no button, no panel, no API call)', async () => {
    const fetcher = server();
    const controller = await ready();
    for (const role of ['event_owner', 'administrator', undefined] as const) {
      const html = renderToStaticMarkup(createElement(RecommendationsSection, {
        token: role ? 'tok' : '', role, onOpenEvent: noop, onSessionExpired: noop, chat: controller,
      }));
      expect(html).toBe('');
    }
    expect(fetcher).not.toHaveBeenCalled();
  });

  it('a customer sees the button inside the recommendations section, through the subscription', async () => {
    const controller = await ready();
    const html = renderToStaticMarkup(createElement(RecommendationsSection, {
      token: 'tok', role: 'customer', onOpenEvent: noop, onSessionExpired: noop, chat: controller,
    }));
    expect(html).toContain('Recomendado para vos');
    expect(html).toContain('Asistente de eventos');
    expect(renderToStaticMarkup(createElement(ChatPanel, { controller, onOpenEvent: noop }))).toContain('id="chat-panel"');
  });

  it('keeps the conversation in memory only, and a disposed panel stops its request', async () => {
    for (const source of [chatApiSource, chatPanelSource]) {
      expect(source).not.toMatch(/localStorage|sessionStorage|indexedDB|document\.cookie|caches\./);
    }
    let signal: AbortSignal | undefined;
    vi.stubGlobal('fetch', vi.fn((_: string, init: RequestInit) => {
      signal = init.signal ?? undefined;
      return new Promise<Response>(() => undefined);
    }));
    const controller = await ready();
    controller.edit('Busco jazz');
    void controller.send();
    await vi.waitFor(() => expect(signal).toBeDefined());
    controller.dispose();
    expect(signal?.aborted).toBe(true);
    expect(controller.getState().turns[0].status).toBe('streaming');
  });
});

describe('Chat answers stream in and show their events safely', () => {
  it('Scenario: Answer streams in (the text grows per token; the two cards appear only after done)', async () => {
    server(() => streamResponse([token('Te recomiendo '), token("'Evento 1' "), token("y 'Evento 2'."), sse('done', done([1, 2]))]));
    const controller = await ready();
    controller.toggle();
    const seen: { text: string; cards: number; status: string }[] = [];
    controller.subscribe(() => {
      const turn = controller.getState().turns[0];
      if (!turn) return;
      const html = markup(controller);
      seen.push({ text: turn.text, cards: (html.match(/class="chat-card"/g) ?? []).length, status: turn.status });
    });
    await ask(controller, 'Busco jazz');
    expect(seen).toEqual([
      { text: '', cards: 0, status: 'streaming' },
      { text: 'Te recomiendo ', cards: 0, status: 'streaming' },
      { text: "Te recomiendo 'Evento 1' ", cards: 0, status: 'streaming' },
      { text: "Te recomiendo 'Evento 1' y 'Evento 2'.", cards: 0, status: 'streaming' },
      { text: "Te recomiendo 'Evento 1' y 'Evento 2'.", cards: 2, status: 'done' },
    ]);
    const html = markup(controller);
    for (const n of [1, 2]) {
      expect(html).toContain(`Evento ${n}</strong>`);
      expect(html).toContain(`Sala ${n}</span>`);
      expect(html).toContain(formatEventDate(event(n).start_at));
    }
    expect(html).not.toContain(DEGRADED_NOTICE);
  });

  it('shows streamed text as provisional until done, outside the live log, and announces it once at done', () => {
    let state = reduceChat({ ...available, open: true, draft: 'Busco jazz' }, { type: 'ask' });
    const turnId = state.turns[0].id;
    state = reduceChat(state, { type: 'frame', id: turnId, frame: { type: 'token', text: 'Te recomiendo jazz.' } });
    let html = renderToStaticMarkup(view(state));
    expect(html).toContain('class="chat-text chat-provisional"');
    expect(html).toMatch(/<ol[^>]*role="log"[^>]*aria-live="polite"/);
    expect(logOf(html)).not.toContain('Te recomiendo jazz.');
    expect(logOf(html)).not.toContain('Busco jazz');
    expect(html).toContain('Te recomiendo jazz.');

    state = reduceChat(state, { type: 'frame', id: turnId, frame: { type: 'done', done: done([1]) } });
    html = renderToStaticMarkup(view(state));
    expect(logOf(html)).toContain('Te recomiendo jazz.');
    expect(logOf(html)).toContain('Evento 1');
    expect(html).not.toContain('chat-provisional');
    expect(html.match(/Te recomiendo jazz\./g)).toHaveLength(1);
  });

  it('Scenario: Answer replaced (only the replace text remains, with the cards and the degraded notice)', async () => {
    server(() => streamResponse([
      token('¡Claro! Por tu interés en el humor, '), token('te recomiendo '), sse('replace', { text: FALLBACK }),
      sse('done', done([3, 4, 5], { degraded: true, fallback_reason: 'invalid_output' })),
    ]));
    const controller = await ready();
    controller.toggle();
    await ask(controller, 'Algo de humor');
    const html = markup(controller);
    expect(controller.getState().turns[0].text).toBe(FALLBACK);
    expect(html).toContain(FALLBACK);
    expect(html).not.toContain('Por tu interés');
    expect(html).not.toContain('te recomiendo');
    expect(html.match(/class="chat-card"/g)).toHaveLength(3);
    expect(html).toContain(DEGRADED_NOTICE);
    expect(DEGRADED_NOTICE).toMatch(/respuesta automática no está disponible/i);
  });

  it('Scenario: Answer text with markup (shown literally, no link or formatting)', async () => {
    const answer = 'Mirá <a href="x">este evento</a> y **bold** <script>alert(1)</script>';
    server(
      () => streamResponse([token(answer), sse('done', done([1]))]),
      () => streamResponse([token('Hola '), sse('replace', { text: '<b>Fijo</b> _x_' }), sse('done', done([2]))]),
    );
    const controller = await ready();
    controller.toggle();
    await ask(controller, '<i>Busco</i> jazz');
    await ask(controller, 'Otra');
    const html = markup(controller);
    expect(html).toContain('Mirá &lt;a href=&quot;x&quot;&gt;este evento&lt;/a&gt; y **bold** &lt;script&gt;');
    expect(html).toContain('&lt;b&gt;Fijo&lt;/b&gt; _x_');
    expect(html).toContain('&lt;i&gt;Busco&lt;/i&gt; jazz');
    expect(html).not.toMatch(/<a[\s>]/);
    expect(html).not.toMatch(/<(b|i|script)>/);
    expect(html).not.toContain('<strong>bold');
    expect(chatPanelSource).not.toMatch(/dangerouslySetInnerHTML|innerHTML/);
  });

  it('Scenario: Stream cut by the network (the partial text is replaced by an error with a retry)', async () => {
    const fetcher = server(
      () => streamResponse([token('Te recomiendo '), token("'Evento 1' ")]),
      () => streamResponse([token('Te recomiendo jazz.'), sse('done', done([1]))]),
    );
    const controller = await ready();
    controller.toggle();
    await ask(controller, 'Busco jazz');
    const failed = controller.getState().turns[0];
    expect(failed).toMatchObject({ status: 'failed', text: '' });
    const html = markup(controller);
    expect(html).not.toContain('Te recomiendo');
    expect(html).toContain('La respuesta se cortó antes de terminar. Podés reintentar.');
    expect(logOf(html)).toContain('La respuesta se cortó');
    expect(html).not.toContain('chat-card');

    const retry = buttons(tree(controller), 'Reintentar');
    expect(retry).toHaveLength(1);
    (retry[0].props.onClick as () => Promise<void>)();
    await vi.waitFor(() => expect(controller.getState().turns[0].status).toBe('done'));
    expect(controller.getState().turns).toHaveLength(1);
    expect(bodies(fetcher)[1]).toEqual(bodies(fetcher)[0]);
    expect(markup(controller)).not.toContain('Reintentar');
  });

  it.each([
    ['a failed connection', () => Promise.reject(new TypeError('Failed to fetch')), 'No se pudo conectar con el servidor'],
    ['a 500', () => Promise.resolve(statusResponse(500)), 'No pudimos responder tu mensaje'],
    ['an invalid frame', () => Promise.resolve(streamResponse([sse('done', { events: 'x' })])), 'Recibimos una respuesta inválida'],
  ])('%s is an error with a retry, and keeps the conversation', async (_, answer, message) => {
    vi.stubGlobal('fetch', vi.fn(answer));
    const controller = await ready();
    controller.toggle();
    await ask(controller, 'Busco jazz');
    const html = markup(controller);
    expect(html).toContain(message);
    expect(buttons(tree(controller), 'Reintentar')).toHaveLength(1);
    expect(controller.getState().availability).toBe('available');
  });

  it('a card opens the existing event detail', async () => {
    server(() => streamResponse([token('Mirá estos.'), sse('done', done([1, 2]))]));
    const controller = await ready();
    await ask(controller, 'Busco jazz');
    const onOpenEvent = vi.fn();
    const cards = elements(tree(controller, onOpenEvent)).filter(element => element.props.className === 'chat-card');
    expect(cards.map(card => card.type)).toEqual(['button', 'button']);
    (cards[1].props.onClick as () => void)();
    expect(onOpenEvent).toHaveBeenCalledWith(id(2));
  });

  it('ignores frames for a turn that is no longer streaming', () => {
    let state = reduceChat({ ...available, draft: 'Busco jazz' }, { type: 'ask' });
    const turnId = state.turns[0].id;
    state = reduceChat(state, { type: 'frame', id: turnId, frame: { type: 'done', done: done([1]) } });
    const after = reduceChat(state, { type: 'frame', id: turnId, frame: { type: 'token', text: 'tarde' } });
    expect(after).toBe(state);
    expect(reduceChat(state, { type: 'failed', id: turnId, kind: 'interrupted', message: 'x' })).toBe(state);
    expect(reduceChat(state, { type: 'frame', id: 99, frame: { type: 'token', text: 'x' } })).toBe(state);
  });
});

describe('Customers can ask for more events in the panel', () => {
  it('Scenario: Ver más (re-sends "Busco jazz" with both cards in shown_event_ids)', async () => {
    const fetcher = server(
      () => streamResponse([token('Te recomiendo dos.'), sse('done', done([1, 2]))]),
      () => streamResponse([token('Hay más.'), sse('done', done([3]))]),
    );
    const controller = await ready();
    controller.toggle();
    await ask(controller, 'Busco jazz');
    const more = buttons(tree(controller), 'Ver más');
    expect(more).toHaveLength(1);
    await (more[0].props.onClick as () => Promise<void>)();
    expect(bodies(fetcher)).toEqual([
      { message: 'Busco jazz', history: [], shown_event_ids: [] },
      { message: 'Busco jazz', history: [], shown_event_ids: [id(1), id(2)] },
    ]);
    const state = controller.getState();
    expect(state.turns.map(turn => turn.label)).toEqual(['Busco jazz', 'Ver más']);
    expect(state.shown).toEqual([id(1), id(2), id(3)]);
  });

  it('Scenario: No more events (no Ver más when has_more is false)', async () => {
    server(() => streamResponse([token('No tengo más eventos próximos para mostrarte.'), sse('done', done([], { has_more: false }))]));
    const controller = await ready();
    controller.toggle();
    await ask(controller, 'Busco jazz');
    expect(markup(controller)).not.toContain('Ver más');
    expect(buttons(tree(controller), 'Ver más')).toEqual([]);
    await controller.more();
    expect(controller.getState().turns).toHaveLength(1);
  });

  it('Scenario: Earlier messages sent as data (the three latest earlier customer messages, no answer)', async () => {
    const answers = [1, 2, 3, 4, 5].map(n => () => streamResponse([token(`Respuesta ${n}.`), sse('done', done([n], { has_more: false }))]));
    const fetcher = server(...answers);
    const controller = await ready();
    for (const message of ['Uno', 'Dos', 'Tres', 'Cuatro', 'Cinco']) await ask(controller, message);
    const fifth = bodies(fetcher)[4];
    expect(fifth.message).toBe('Cinco');
    expect(fifth.history).toEqual(['Dos', 'Tres', 'Cuatro']);
    expect(JSON.stringify(bodies(fetcher))).not.toContain('Respuesta');
    expect(bodies(fetcher).map(body => body.history)).toEqual([[], ['Uno'], ['Uno', 'Dos'], ['Uno', 'Dos', 'Tres'], ['Dos', 'Tres', 'Cuatro']]);
  });

  it('a Ver más is not an earlier message, and re-sends the history of the answer it extends', async () => {
    const fetcher = server(
      () => streamResponse([token('A.'), sse('done', done([1]))]),
      () => streamResponse([token('B.'), sse('done', done([2]))]),
      () => streamResponse([token('C.'), sse('done', done([3]))]),
      () => streamResponse([token('D.'), sse('done', done([4]))]),
    );
    const controller = await ready();
    await ask(controller, 'Me interesa una charla de software');
    await ask(controller, '¿Cuándo es y dónde?');
    await controller.more();
    await ask(controller, '¿Y teatro?');
    expect(bodies(fetcher).map(({ message, history }) => ({ message, history }))).toEqual([
      { message: 'Me interesa una charla de software', history: [] },
      { message: '¿Cuándo es y dónde?', history: ['Me interesa una charla de software'] },
      { message: '¿Cuándo es y dónde?', history: ['Me interesa una charla de software'] },
      { message: '¿Y teatro?', history: ['Me interesa una charla de software', '¿Cuándo es y dónde?'] },
    ]);
    expect(earlierMessages(controller.getState().turns)).toEqual(['Me interesa una charla de software', '¿Cuándo es y dónde?', '¿Y teatro?']);
  });

  it('offers Ver más on the latest answer only, and never while an answer streams', async () => {
    const gate = deferred();
    server(
      () => streamResponse([token('A.'), sse('done', done([1]))]),
      () => streamResponse([token('B.'), sse('done', done([2]))], { held: 1, gate: gate.promise }),
    );
    const controller = await ready();
    await ask(controller, 'Busco jazz');
    const second = ask(controller, 'Busco tango');
    await vi.waitFor(() => expect(controller.getState().turns[1]?.text).toBe('B.'));
    expect(buttons(tree(controller), 'Ver más')).toEqual([]);
    await controller.more();
    expect(controller.getState().turns).toHaveLength(2);
    gate.resolve();
    await second;
    expect(buttons(tree(controller), 'Ver más')).toHaveLength(1);
  });

  it('sends the events of every card shown, at most the latest 50', async () => {
    const shown = Array.from({ length: 48 }, (_, n) => id(n + 1));
    expect(rememberShown(shown, [id(49), id(50), id(51)])).toEqual([...shown.slice(1), id(49), id(50), id(51)]);
    expect(rememberShown([id(1), id(2)], [id(1), id(3), id(3)])).toEqual([id(2), id(1), id(3)]);
    expect(rememberShown([], [])).toEqual([]);

    const answers = Array.from({ length: 18 }, (_, turn) => () =>
      streamResponse([token('Más.'), sse('done', done([3 * turn + 1, 3 * turn + 2, 3 * turn + 3]))]));
    const fetcher = server(...answers);
    const controller = await ready();
    await ask(controller, 'Busco jazz');
    for (let n = 1; n < 18; n++) await controller.more();
    const sent = bodies(fetcher).map(body => body.shown_event_ids);
    expect(sent[16]).toHaveLength(48);
    expect(sent[17]).toHaveLength(50);
    expect(sent[17][0]).toBe(id(2));
    expect(sent[17][49]).toBe(id(51));
    expect(controller.getState().shown).toHaveLength(50);
  });
});
