import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { afterEach, describe, expect, it, vi } from 'vitest';
import RecommendationsSection from './RecommendationsSection';

const noop = () => undefined;
const render = (role: 'customer' | 'event_owner' | 'administrator' | undefined, token = 'tok') =>
  renderToStaticMarkup(createElement(RecommendationsSection, { token, role, onOpenEvent: noop, onSessionExpired: noop }));
afterEach(() => vi.unstubAllGlobals());

describe('Recommendations section for the signed-in session', () => {
  it('shows the carousel and the preferences panel to a customer', () => {
    const markup = render('customer');
    expect(markup).toContain('Recomendado para vos');
    expect(markup).toContain('Tus preferencias');
  });

  it('renders nothing and calls nothing for an event owner, an administrator or a visitor', () => {
    const fetcher = vi.fn();
    vi.stubGlobal('fetch', fetcher);
    for (const role of ['event_owner', 'administrator', undefined] as const) {
      expect(render(role, role ? 'tok' : '')).toBe('');
    }
    expect(fetcher).not.toHaveBeenCalled();
  });
});
