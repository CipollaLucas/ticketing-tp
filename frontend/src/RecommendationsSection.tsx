import { useCallback, useEffect, useMemo, useRef } from 'react';
import { ChatPanel, type ChatController } from './ChatPanel';
import type { Role } from './coreApi';
import { PreferencesPanel } from './PreferencesPanel';
import { RecommendationsCarousel } from './RecommendationsCarousel';
import { createRecommendationsController, isCustomerSession } from './recommendationsController';

type Props = {
  token: string;
  role: Role | undefined;
  onOpenEvent: (eventId: string) => void;
  onSessionExpired: () => void;
  /** The session's event chat (kept by the application, so it outlives this page). */
  chat?: ChatController;
};

function CustomerRecommendations({ token, onOpenEvent, onSessionExpired, chat }: Omit<Props, 'role'>) {
  const expired = useRef(onSessionExpired);
  useEffect(() => { expired.current = onSessionExpired; });
  // Stable, so that a re-render of the application does not reload the preferences.
  const sessionExpired = useCallback(() => expired.current(), []);
  const controller = useMemo(
    () => createRecommendationsController({ token, role: 'customer', onSessionExpired: sessionExpired }),
    [token, sessionExpired],
  );
  useEffect(() => {
    void controller.load();
    return () => controller.dispose();
  }, [controller]);
  return <section className="recommendations-section" aria-label="Recomendaciones personalizadas">
    <RecommendationsCarousel controller={controller} onOpenEvent={onOpenEvent} />
    <PreferencesPanel token={token} onSaved={() => void controller.load()} onSessionExpired={sessionExpired} />
    {chat && <ChatPanel controller={chat} onOpenEvent={onOpenEvent} />}
  </section>;
}

/** Nothing is rendered, and nothing is called, unless the session is a logged-in customer. */
export default function RecommendationsSection({ role, ...rest }: Props) {
  return isCustomerSession(rest.token, role) ? <CustomerRecommendations {...rest} /> : null;
}
