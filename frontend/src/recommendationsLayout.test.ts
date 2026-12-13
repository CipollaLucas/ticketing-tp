import { describe, expect, it } from 'vitest';
import appCss from './App.css?raw';

describe('Recommendations section layout', () => {
  // Both the desktop rule and the one inside the 980 px media query.
  const columns = [...appCss.matchAll(/\.recommendations-section\{([^}]*)\}/g)]
    .map(match => /grid-template-columns:([^;]+)/.exec(match[1])?.[1]).filter((value): value is string => Boolean(value));

  it('every grid track of the section is shrinkable, so the non-wrapping carousel cannot widen the page', () => {
    const declared = columns;
    expect(declared).toHaveLength(2);
    for (const value of declared) expect(value.replace(/minmax\([^)]*\)/g, '')).not.toMatch(/\d\s*fr/);
    expect(declared).toContain('minmax(0,1fr)');
  });

  it('keeps the carousel scrolling inside its own box with room for the focus ring', () => {
    expect(appCss).toContain('.reco-list{list-style:none;margin:-2px;padding:6px;display:flex;gap:16px;overflow-x:auto}');
  });
});
