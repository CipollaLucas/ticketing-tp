/**
 * The event chat's side panel (stage-ii-event-chat design D16). Its state is a reducer kept outside
 * React in a controller, so every rule can be tested without a DOM, and so the conversation can
 * belong to the session (the application keeps the controller) rather than to the catalog page:
 * it survives opening an event's detail and is dropped, with its request, at logout. It lives in
 * memory only. The panel is shown only after one probe per session found the chat route.
 */
import { useEffect, useRef, useSyncExternalStore, type ReactNode, type Ref } from 'react';
import {
  CHAT_MAX_HISTORY, CHAT_MAX_LENGTH, CHAT_MAX_SHOWN, ChatError, probeChat, streamChat,
  type ChatDone, type ChatFailure, type ChatFrame, type ChatProbe,
} from './chatApi';
import { SESSION_EXPIRED_MESSAGE } from './coreApi';
import { formatEventDate } from './eventApi';

export const DEGRADED_NOTICE = 'La respuesta automática no está disponible en este momento.';
export const MORE_LABEL = 'Ver más';
const ERROR_MESSAGE = 'No pudimos responder tu mensaje. Podés reintentar.';

export type ChatTurn = {
  id: number;
  /** What the log shows as the customer's message ("Ver más" for a request for more). */
  label: string;
  /** What is sent, and sent again by "Ver más" or a retry: a message and its earlier messages. */
  request: { message: string; history: string[] };
  /** Written by the customer: only these count as earlier messages. */
  typed: boolean;
  status: 'streaming' | 'done' | 'failed';
  /** Provisional while streaming; the answer once done; empty after a failure. */
  text: string;
  result: ChatDone | null;
  error: string;
};

export type ChatState = {
  /**
   * pending until the session's probe answers (nothing is shown); hidden after the probe or a
   * message found no chat (for the session); expired after a 401.
   */
  availability: 'pending' | 'available' | 'hidden' | 'expired';
  open: boolean;
  draft: string;
  turns: ChatTurn[];
  /** The events of every card shown in the conversation, oldest first, at most the latest 50. */
  shown: string[];
  /** The wait after too many messages. */
  notice: string;
  nextId: number;
};

export type ChatAction =
  | { type: 'probed'; result: ChatProbe }
  | { type: 'toggle' }
  | { type: 'close' }
  | { type: 'edit'; text: string }
  | { type: 'ask' }
  | { type: 'more' }
  | { type: 'retry' }
  | { type: 'frame'; id: number; frame: ChatFrame }
  | { type: 'failed'; id: number; kind: ChatFailure; message: string };

export const initialChatState: ChatState = {
  availability: 'pending', open: false, draft: '', turns: [], shown: [], notice: '', nextId: 1,
};

/** Counted in code points, as the server counts; the field is never truncated. */
export function messageProblem(text: string): 'blank' | 'too_long' | null {
  if ([...text].length > CHAT_MAX_LENGTH) return 'too_long';
  return text.trim() ? null : 'blank';
}

const streaming = (state: ChatState) => state.turns.some(turn => turn.status === 'streaming');
const idle = (state: ChatState) => state.availability === 'available' && !streaming(state);

export function canSend(state: ChatState): boolean {
  return idle(state) && messageProblem(state.draft) === null;
}

/** The customer's own latest earlier messages, oldest first: never an answer, never a "Ver más". */
export function earlierMessages(turns: readonly ChatTurn[]): string[] {
  return turns.filter(turn => turn.typed).map(turn => turn.request.message).slice(-CHAT_MAX_HISTORY);
}

/** Adds the events of the cards just shown, keeping the latest 50. */
export function rememberShown(shown: readonly string[], ids: readonly string[]): string[] {
  const fresh = [...new Set(ids)];
  return [...shown.filter(id => !fresh.includes(id)), ...fresh].slice(-CHAT_MAX_SHOWN);
}

function newTurn(state: ChatState, label: string, request: ChatTurn['request'], typed: boolean): ChatState {
  const turn: ChatTurn = { id: state.nextId, label, request, typed, status: 'streaming', text: '', result: null, error: '' };
  return { ...state, notice: '', turns: [...state.turns, turn], nextId: state.nextId + 1 };
}

function withTurn(state: ChatState, index: number, turn: ChatTurn): ChatState {
  return { ...state, turns: state.turns.map((current, at) => (at === index ? turn : current)) };
}

/**
 * Streamed text is provisional: `token` appends, `replace` swaps all of it, and only `done` makes
 * it the answer and brings its cards. A failure never leaves partial text behind.
 */
export function reduceChat(state: ChatState, action: ChatAction): ChatState {
  const last = state.turns[state.turns.length - 1];
  switch (action.type) {
    case 'probed': {
      if (state.availability !== 'pending') return state;
      const availability = action.result === 'available' ? 'available' : action.result === 'unauthorized' ? 'expired' : 'hidden';
      return { ...state, availability };
    }
    case 'toggle': return state.availability === 'available' ? { ...state, open: !state.open } : state;
    case 'close': return state.open ? { ...state, open: false } : state;
    case 'edit': return { ...state, draft: action.text };
    case 'ask': {
      if (!canSend(state)) return state;
      const message = state.draft.trim();
      return { ...newTurn(state, message, { message, history: earlierMessages(state.turns) }, true), draft: '' };
    }
    case 'more':
      // The message behind the latest answer, with its own earlier messages, so the server
      // retrieves the same topic; the shown events are added when it is sent.
      return idle(state) && last?.status === 'done' && last.result?.has_more
        ? newTurn(state, MORE_LABEL, last.request, false) : state;
    case 'retry':
      return idle(state) && last?.status === 'failed'
        ? { ...withTurn(state, state.turns.length - 1, { ...last, status: 'streaming', text: '', error: '' }), notice: '' }
        : state;
    case 'frame': {
      const index = state.turns.findIndex(turn => turn.id === action.id);
      const turn = state.turns[index];
      if (!turn || turn.status !== 'streaming') return state;
      const { frame } = action;
      if (frame.type === 'token') return withTurn(state, index, { ...turn, text: turn.text + frame.text });
      if (frame.type === 'replace') return withTurn(state, index, { ...turn, text: frame.text });
      return {
        ...withTurn(state, index, { ...turn, status: 'done', result: frame.done }),
        shown: rememberShown(state.shown, frame.done.events.map(event => event.id)),
      };
    }
    case 'failed': {
      const index = state.turns.findIndex(turn => turn.id === action.id);
      const turn = state.turns[index];
      if (!turn || turn.status !== 'streaming') return state;
      const failed = withTurn(state, index, { ...turn, status: 'failed', text: '', error: action.message });
      switch (action.kind) {
        case 'unauthorized': return { ...failed, availability: 'expired', open: false };
        case 'forbidden': case 'unavailable': return { ...state, availability: 'hidden', open: false };
        case 'rate_limited':
          // Nothing was answered: the turn goes, the conversation stays, and a typed message
          // goes back to an empty field.
          return {
            ...state, notice: action.message, turns: state.turns.filter((_, at) => at !== index),
            draft: turn.typed && state.draft === '' ? turn.request.message : state.draft,
          };
        default: return failed;
      }
    }
  }
}

export type ChatController = {
  getState: () => ChatState;
  subscribe: (listener: () => void) => () => void;
  toggle: () => void;
  close: () => void;
  edit: (text: string) => void;
  send: () => Promise<void>;
  more: () => Promise<void>;
  retry: () => Promise<void>;
  /** Asks once per controller (that is, per session) whether the chat route exists. */
  probe: () => Promise<void>;
  /** Stops the probe or the message in flight; the controller can still be used afterwards. */
  dispose: () => void;
};

type ControllerOptions = {
  token: string; stream?: typeof streamChat; probe?: typeof probeChat; onSessionExpired?: () => void;
};

export function createChatController(options: ControllerOptions): ChatController {
  const stream = options.stream ?? streamChat;
  const ask = options.probe ?? probeChat;
  let state = initialChatState;
  let inflight: AbortController | null = null;
  let probing: Promise<void> | null = null;
  let probeInflight: AbortController | null = null;
  const listeners = new Set<() => void>();

  function apply(action: ChatAction) {
    const next = reduceChat(state, action);
    if (next === state) return;
    state = next;
    listeners.forEach(listener => listener());
  }

  async function start(action: ChatAction): Promise<void> {
    const before = state;
    apply(action);
    const turn = state.turns[state.turns.length - 1];
    if (state === before || turn?.status !== 'streaming') return;
    const controller = new AbortController();
    inflight = controller;
    const live = () => !controller.signal.aborted;
    try {
      const done = await stream(options.token, { ...turn.request, shown_event_ids: state.shown }, {
        signal: controller.signal,
        onFrame: frame => { if (live()) apply({ type: 'frame', id: turn.id, frame }); },
      });
      if (live()) apply({ type: 'frame', id: turn.id, frame: { type: 'done', done } });
    } catch (error) {
      if (!live()) return;
      const failure = error instanceof ChatError ? error : new ChatError('error', ERROR_MESSAGE);
      apply({ type: 'failed', id: turn.id, kind: failure.kind, message: failure.message });
      if (failure.kind === 'unauthorized') options.onSessionExpired?.();
    } finally {
      if (inflight === controller) inflight = null;
    }
  }

  function probe(): Promise<void> {
    // Every mount of the panel asks; only the first ask of the session sends the probe.
    if (probing) return probing;
    if (state.availability !== 'pending') return Promise.resolve();
    const controller = new AbortController();
    probeInflight = controller;
    probing = (async () => {
      try {
        const result = await ask(options.token, controller.signal);
        if (controller.signal.aborted) return;
        apply({ type: 'probed', result });
        if (result === 'unauthorized') options.onSessionExpired?.();
      } catch {
        if (!controller.signal.aborted) apply({ type: 'probed', result: 'hidden' });
      } finally {
        if (probeInflight === controller) probeInflight = null;
        // An aborted probe answered nothing: a later ask may send it again.
        if (controller.signal.aborted) probing = null;
      }
    })();
    return probing;
  }

  return {
    getState: () => state,
    subscribe(listener) { listeners.add(listener); return () => { listeners.delete(listener); }; },
    toggle: () => apply({ type: 'toggle' }),
    close: () => apply({ type: 'close' }),
    edit: text => apply({ type: 'edit', text }),
    send: () => start({ type: 'ask' }),
    more: () => start({ type: 'more' }),
    retry: () => start({ type: 'retry' }),
    probe,
    dispose() {
      inflight?.abort();
      inflight = null;
      probeInflight?.abort();
    },
  };
}

/** The part of a React keyboard event the handlers read. */
export type ChatKeyEvent = {
  key: string; shiftKey?: boolean; nativeEvent?: { isComposing?: boolean }; preventDefault: () => void;
};

/** Enter sends; Shift+Enter writes a new line, and an IME composition keeps its Enter. */
export function handleChatFieldKeyDown(event: ChatKeyEvent, send: () => void): void {
  if (event.key !== 'Enter' || event.shiftKey || event.nativeEvent?.isComposing) return;
  event.preventDefault();
  send();
}

/** Escape, anywhere in the panel, closes it. */
export function handleChatPanelKeyDown(event: ChatKeyEvent, close: () => void): void {
  if (event.key !== 'Escape' || event.nativeEvent?.isComposing) return;
  event.preventDefault();
  close();
}

type Handlers = {
  onToggle: () => void;
  onDraft: (text: string) => void;
  onSend: () => unknown;
  onMore: () => unknown;
  onRetry: () => unknown;
  onOpenEvent: (eventId: string) => void;
  onFieldKeyDown: (event: ChatKeyEvent) => void;
  onPanelKeyDown: (event: ChatKeyEvent) => void;
};

/**
 * What the view's controls do. Sending (by Enter, the button, "Ver más" or a retry) keeps the
 * focus in the field; Escape closes the panel and gives the focus back to the toggle. Opening asks
 * for the field's focus once the panel is shown (`onOpening`).
 */
export function chatViewHandlers(controller: ChatController, options: {
  onOpenEvent: (eventId: string) => void; focusToggle: () => void; focusField: () => void; onOpening?: () => void;
}): Handlers {
  const start = (run: () => Promise<void>) => {
    const running = run();
    options.focusField();
    return running;
  };
  return {
    onToggle() {
      if (!controller.getState().open) options.onOpening?.();
      controller.toggle();
    },
    onDraft: controller.edit,
    onSend: () => start(controller.send),
    onMore: () => start(controller.more),
    onRetry: () => start(controller.retry),
    onOpenEvent: options.onOpenEvent,
    onFieldKeyDown: event => handleChatFieldKeyDown(event, () => { void start(controller.send); }),
    onPanelKeyDown: event => handleChatPanelKeyDown(event, () => {
      controller.close();
      options.focusToggle();
    }),
  };
}

type ViewProps = Handlers & {
  state: ChatState;
  toggleRef?: Ref<HTMLButtonElement>;
  fieldRef?: Ref<HTMLTextAreaElement>;
  bodyRef?: Ref<HTMLDivElement>;
};

/** One turn. A plain function (not a component), so the whole view is a tree of DOM elements. */
function turnContent(turn: ChatTurn, latest: boolean, props: ViewProps): ReactNode {
  const result = turn.status === 'done' ? turn.result : null;
  const provisional = turn.status === 'streaming';
  return <>
    <p className="chat-question"><span className="chat-sr">Vos: </span>{turn.label}</p>
    {turn.status === 'failed'
      ? <div className="chat-error"><p>{turn.error}</p>
        {latest && <button type="button" className="btn btn-outline" onClick={props.onRetry}>Reintentar</button>}</div>
      : <div className="chat-answer"><span className="chat-sr">Asistente: </span>
        {turn.text
          ? <p className={provisional ? 'chat-text chat-provisional' : 'chat-text'}>{turn.text}</p>
          : provisional && <p className="chat-typing">Buscando eventos…</p>}
        {result?.degraded && <p className="chat-degraded">{DEGRADED_NOTICE}</p>}
        {result && result.events.length > 0 && <ul className="chat-cards" aria-label="Eventos sugeridos">
          {result.events.map(event => <li key={event.id}>
            <button type="button" className="chat-card" onClick={() => props.onOpenEvent(event.id)}>
              <strong>{event.name}</strong>
              <span>{event.venue}</span>
              <time dateTime={event.start_at}>{formatEventDate(event.start_at)}</time>
            </button>
          </li>)}
        </ul>}
        {result?.has_more && latest
          && <button type="button" className="btn btn-outline chat-more" onClick={props.onMore}>{MORE_LABEL}</button>}
      </div>}
  </>;
}

/**
 * Pure rendering of the panel: no hooks. Text from the model is plain React text, never HTML.
 * The log is the live region and holds finished turns only, so assistive technology announces an
 * answer once, at `done`; the turn being streamed is shown below it, outside the live region.
 */
export function ChatView(props: ViewProps) {
  const { state } = props;
  // Nothing until the probe found the route, so the button never flashes on a page without chat.
  if (state.availability === 'pending' || state.availability === 'hidden') return null;
  if (state.availability === 'expired') {
    return <div className="chat"><p className="chat-expired" role="alert">{SESSION_EXPIRED_MESSAGE}</p></div>;
  }
  const latest = state.turns[state.turns.length - 1];
  const pending = latest?.status === 'streaming' ? latest : null;
  const finished = pending ? state.turns.slice(0, -1) : state.turns;
  const length = [...state.draft].length;
  const tooLong = messageProblem(state.draft) === 'too_long';
  return <div className="chat">
    <button type="button" className="btn btn-dark chat-toggle" aria-expanded={state.open} aria-controls="chat-panel"
      ref={props.toggleRef} onClick={props.onToggle}>Asistente de eventos</button>
    <aside id="chat-panel" className="chat-panel" aria-labelledby="chat-title" hidden={!state.open}
      onKeyDown={event => props.onPanelKeyDown(event)}>
      <h2 id="chat-title">Buscá eventos con tus palabras</h2>
      <div className="chat-body" ref={props.bodyRef}>
        {state.turns.length === 0 && <p className="chat-intro">Contame qué tenés ganas de hacer y te sugiero eventos próximos.</p>}
        <ol className="chat-log" role="log" aria-live="polite" aria-label="Conversación">
          {finished.map(turn => <li key={turn.id} className="chat-turn">{turnContent(turn, turn === latest, props)}</li>)}
        </ol>
        {pending && <div className="chat-turn chat-pending">{turnContent(pending, true, props)}</div>}
      </div>
      {state.notice && <p className="chat-notice" role="alert">{state.notice}</p>}
      <form className="chat-form" onSubmit={event => { event.preventDefault(); props.onSend(); }}>
        <label htmlFor="chat-message">Tu mensaje</label>
        <textarea id="chat-message" name="message" rows={2} ref={props.fieldRef} value={state.draft}
          aria-invalid={tooLong} aria-describedby="chat-counter chat-hint"
          onChange={event => props.onDraft(event.target.value)} onKeyDown={event => props.onFieldKeyDown(event)} />
        <p id="chat-counter" className={tooLong ? 'chat-counter chat-too-long' : 'chat-counter'}>
          {`${length} / ${CHAT_MAX_LENGTH}`}{tooLong ? ` · Máximo ${CHAT_MAX_LENGTH} caracteres` : ''}</p>
        <p id="chat-hint" className="chat-hint">Enter envía, Shift+Enter agrega una línea y Escape cierra el panel.</p>
        <button type="submit" className="btn btn-dark" disabled={!canSend(state)}>Enviar</button>
      </form>
    </aside>
  </div>;
}

type Props = { controller: ChatController; onOpenEvent: (eventId: string) => void };

export function ChatPanel({ controller, onOpenEvent }: Props) {
  const state = useSyncExternalStore(controller.subscribe, controller.getState, controller.getState);
  const toggleRef = useRef<HTMLButtonElement>(null);
  const fieldRef = useRef<HTMLTextAreaElement>(null);
  const bodyRef = useRef<HTMLDivElement>(null);
  const focusOnOpen = useRef(false);
  // The session's probe: the controller sends it once, whatever the number of mounts.
  useEffect(() => { void controller.probe(); }, [controller]);
  // The field can take the focus only once the panel is no longer hidden.
  useEffect(() => {
    if (!state.open || !focusOnOpen.current) return;
    focusOnOpen.current = false;
    fieldRef.current?.focus();
  }, [state.open]);
  // Keep the latest text in view, also when the panel opens again.
  useEffect(() => {
    const body = bodyRef.current;
    if (body) body.scrollTop = body.scrollHeight;
  }, [state.turns, state.open]);
  const handlers = chatViewHandlers(controller, {
    onOpenEvent,
    focusToggle: () => toggleRef.current?.focus(),
    focusField: () => fieldRef.current?.focus(),
    onOpening: () => { focusOnOpen.current = true; },
  });
  return <ChatView state={state} {...handlers} toggleRef={toggleRef} fieldRef={fieldRef} bodyRef={bodyRef} />;
}
