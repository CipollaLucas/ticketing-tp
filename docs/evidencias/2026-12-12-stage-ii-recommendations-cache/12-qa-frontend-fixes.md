# 12. Frontend fixes from the QA review of PR #117 (FW-B)

Source: `docs/evidencias/2026-12-13-stage-ii-agent-review/qa-review.md`, findings F-QA-02 (ui-layout) and
F-QA-03 (ui-state), both low severity. Branch `feat/stage-ii-recommendations-cache`. All results below are
real outputs of the runs described; the reviewers' record was not edited.

## Defect 1 (F-QA-02): the recommendations section overflows at narrow widths

- **Cause:** `frontend/src/App.css`, the `@media(max-width:980px)` rule used `grid-template-columns:1fr`, which is
  `minmax(auto,1fr)`. The single column grew to the min-content width of the non-wrapping `.reco-list`
  (10 cards x 230 px plus gaps, 2,456 px), widened the page and pushed the "Guardar preferencias" button off screen.
- **Fix:** `grid-template-columns:minmax(0,1fr)`. No sibling rule is affected: the other
  `1fr` tracks in the file (for example the 980 px `.event-grid` and the 750 px `.core-workspace .two-panels`) hold
  wrapping text, and the QA reproduction showed the anonymous catalog at 390 px does not overflow. The focus-ring
  rule `.reco-list{margin:-2px;padding:6px}` is untouched and pinned by a test.
- **Test (fails without the fix):** `frontend/src/recommendationsLayout.test.ts` reads `App.css` as raw text and asserts
  that every `.recommendations-section` grid declaration (desktop and 980 px) has no bare `fr` track and that
  `minmax(0,1fr)` is present, and that the `.reco-list` rule is unchanged. Vitest blanks CSS by default, so
  `frontend/vite.config.ts` gained `test: { css: { include: [/App\.css/] } }` (plus the `vitest/config` type reference).
  RED, before the CSS change: `expected '1fr' not to match /\d\s*fr/`.

## Defect 2 (F-QA-03): a failed load is reported as a failed save

- **Cause:** `loadStoredPreferences` mapped every non-404/503 failure to the same `failed` action as a save, and the view
  rendered it as "No se guardaron tus preferencias: ...". With Recommendations down the Gateway returns 504, so the panel
  claimed a failed save before the customer had saved anything, and left an empty enabled field that a later save
  would use to overwrite stored text the customer never saw.
- **Fix (`frontend/src/PreferencesPanel.tsx`):**
  - New state `load-error` and actions `load-failed` and `retry`. Loading failures produce `load-failed`; save failures
    still produce `failed`. The 404/503 hiding (`hidden`) and the 401 handling (session-expired callback) are unchanged.
  - Message: "No pudimos cargar tus preferencias guardadas: <detail>" (role `alert`), distinct from "No se guardaron tus
    preferencias: <detail>".
  - A "Reintentar" button (not shown when the cause is an expired session) goes back to `loading` and reloads.
  - The field and the save button stay disabled in `load-error`, so a save cannot overwrite unseen text.
- **Tests (`frontend/src/PreferencesPanel.test.tsx`), all fail without the fix:**
  - 500 and 504 loads produce `load-failed`, state `load-error`, the new message, `role="alert"`, "Reintentar",
    a disabled field and a disabled save button, and never the save message.
  - A failed save keeps "No se guardaron..." and shows no retry.
  - Retry goes `load-error` to `loading` to `idle` with the loaded text.
  - An expired session shows its message without retry.
  - RED, before the change: 5 failing tests (the existing load assertions expecting `load-failed`, the new scenario, the
    retry and expired-session tests, and the layout test above).

## Checks on the committed code (in `frontend/`)

| Command | Result |
|---|---|
| `npx vitest run` | `Test Files 10 passed (10)`, `Tests 73 passed (73)` (baseline 67; +6) |
| `npx tsc --noEmit` | exit 0, no output |
| `npx eslint .` | exit 0, no output (run before the build, so `dist/` does not exist) |
| `npm run build` | `tsc -b && vite build`: `37 modules transformed`, `built in 2.13s`; the generated `dist/` and `tsconfig.tsbuildinfo` were deleted afterwards |

## Live browser verification (real Chromium, Playwright 1.62.0)

Stack: Compose project `h5-gateway-uat` only, files `docker-compose.h3-contract.yml`, `docker-compose.h4-live.yml`,
`docker-compose.h5-gateway-preview.yml`, **without** the Ollama overlay (the embedding provider is disabled, so
recommendations are degraded and the carousel still renders). Images were already built (`up --no-build`); the
Identity and Recommendations images predate the backend fixes of this wave, which do not affect these checks.
Procedure: `docs/ETAPA-II-DEMO-GUIA.md` sections 3-5 (databases, migrations, contract and admin seeds, services,
`python -m demo.seed`). Secrets came from the owner's local env file sourced inside each shell command; nothing
was printed or written. Vite ran on `127.0.0.1:5183` with `VITE_API_PROXY_TARGET=http://127.0.0.1:8091`.
The driver scripts are scratch copies adapted from the QA tools (`qa_overflow2.py`, `qa_browser_prefs.py`) and are not committed.

### (a) Page width and save-button reachability, customer `demo-jazz`, "Explorar"

Before the fix (pre-fix `App.css` and `PreferencesPanel.tsx` restored temporarily, then reverted with `git checkout HEAD --`):

```
before 980 desktop {"innerWidth": 980, "scrollWidth": 2503, "section": 980, "list": 2456, "saveLeft": 72, "saveRight": 2478} OVERFLOW
before 768 desktop {"innerWidth": 768, "scrollWidth": 2492, "section": 768, "list": 2456, "saveLeft": 61, "saveRight": 2467} OVERFLOW
before 390 mobile {"innerWidth": 1560, "scrollWidth": 2474, "section": 390, "list": 2456, "saveLeft": 43, "saveRight": 2449} OVERFLOW
```

(`innerWidth` 1,560 at 390 is the mobile layout viewport growing to the overflowing content; the check compares against the configured width.)

After the fix:

```
after 980 desktop {"innerWidth": 980, "scrollWidth": 980, "section": 980, "list": 886, "saveLeft": 72, "saveRight": 908} FITS
after 768 desktop {"innerWidth": 768, "scrollWidth": 768, "section": 768, "list": 695, "saveLeft": 61, "saveRight": 707} FITS
after 390 mobile {"innerWidth": 390, "scrollWidth": 390, "section": 390, "list": 355, "saveLeft": 43, "saveRight": 348} FITS
after RESULT no horizontal overflow, save button reachable at 980/768/390
```

The carousel now scrolls inside its own list. Screenshots: `12-qa-frontend-fixes/after-section-980.png`,
`12-qa-frontend-fixes/after-section-390.png`.

### (b) Recommendations stopped by Compose service name (`stop h5-recommendations`)

Before the fix, the panel text was the save message:

```
panel alert text: 'No se guardaron tus preferencias: Error HTTP 504'
FAIL panel shows the load-failure message
FAIL panel does NOT show the save message
FAIL textarea and save are locked
PASS carousel shows its error state with Reintentar
```

After the fix:

```
PASS healthy: no load error, no save message
  dc stop h5-recommendations -> exit 0
  panel alert text: 'No pudimos cargar tus preferencias guardadas: Error HTTP 504\n\nReintentar'
PASS panel shows the load-failure message
PASS panel does NOT show the save message
PASS textarea and save are locked
  carousel state text: 'Recomendado para vos\n\nNo pudimos cargar las recomendaciones. Podés reintentar.\n\nReintentar'
PASS carousel shows its error state with Reintentar
PASS retry while down keeps the load-failure message
  dc up -d --no-build --wait h5-recommendations -> exit 0
PASS after restart, Reintentar loads the panel (field enabled, no alert)
after RESULT ALL PASS
```

Screenshots: `12-qa-frontend-fixes/after-outage.png` (carousel error state and the new panel message) and
`12-qa-frontend-fixes/after-recovered.png` (panel loaded again after the restart and "Reintentar").
The service was restarted by `up -d --no-build --wait h5-recommendations` and was healthy again.

### Existing browser UAT

`RUNNER_TEMP=<scratch> H5_DISPOSABLE_BROWSER_UAT=yes H5_UAT_BASE=http://127.0.0.1:5183 python scripts/h5_react_browser_uat.py`
exited **0**. Final lines: `PASS: Stage II recommendations carousel and preferences panel in real Chromium, see PASS lines above`,
after PASS lines for the carousel, keyboard, focus ring (`px cut per side: 0.0`), Enter and Space, `Vary: Authorization`,
ETag revalidation, 501-character block and save, owner and admin without carousel, and session expiry on load and on save.
One line is `INFO` (ETag revalidation not observable on a remount under the dev server's StrictMode), as before.

### Teardown

`docker compose -p h5-gateway-uat ... down --remove-orphans` (no `-v`): 0 containers left in the project, network
removed. Vite (npm and node processes) stopped by PID. Ports 8091, 5173 and 5183 are free.

## Notes and limits

- The UAT does not yet assert narrow-viewport width or the load-failure message; the vitest tests and the scratch browser runs above cover them. Adding a browser UAT assertion was not in this unit.
- Out of scope, not changed: treating 502/504 like 503 and hiding the section (a QA option), and the visual style of disabled buttons inside `.prefs-panel` (the locked save button keeps the dark fill; it is disabled and cannot be clicked).
