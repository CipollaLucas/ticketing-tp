import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import CoreWorkspace, { defaultTab } from './CoreWorkspace';
import type { Role, Session } from './coreApi';

const session = (role: Role): Session => ({
  token: 'tok', identity: { id: 'u1', username: 'u', display_name: 'Ana', role },
});
const render = (role: Role) => renderToStaticMarkup(
  createElement(CoreWorkspace, { session: session(role), onSessionChange: () => undefined }));

describe('Workspace tab after the session survived a navigation', () => {
  it('picks the default tab of each role, as right after logging in', () => {
    expect(defaultTab('customer')).toBe('buy');
    expect(defaultTab('event_owner')).toBe('manage');
    expect(defaultTab('administrator')).toBe('roles');
    expect(defaultTab(undefined)).toBe('buy');
  });

  it('lands an event owner on Mis eventos and an administrator on Roles, not on the purchase tab', () => {
    const owner = render('event_owner');
    expect(owner).toContain('Crear borrador');
    expect(owner).not.toContain('Elegí tu evento');
    const admin = render('administrator');
    expect(admin).toContain('Asignación de rol');
    expect(admin).not.toContain('Elegí tu evento');
  });

  it('keeps a customer on the purchase tab', () => {
    expect(render('customer')).toContain('Elegí tu evento');
  });
});
