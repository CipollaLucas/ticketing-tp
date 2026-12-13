# Stage I visual check — desktop and mobile (2026-12-04)

Change: `stage-i-openspec-closure`, task 3.5. This check covers the visual-review tasks of `frontend-react-experience` and `frontend-live-catalog`.

## What was checked

- **Code:** the frontend and backend code of `main` at `ca40c92`. The `chore/stage-i-openspec-closure` branch does not touch `frontend/` or `backend/`.
- **Runtime:** the Legacy stack from `docker-compose.yml`, opened at `http://127.0.0.1:5173/` with the catalog in "Eventos reales" mode.
- **Data:** local demo data created with the API. One event is published ("Festival demo Etapa I") and one is a draft.
- **Browser:** headless Google Chrome 149, driven by `playwright-core` 1.65.
- **Viewports:** desktop at 1280×800 and mobile at 390×844 (touch, mobile emulation).

## Results

| Screenshot | Viewport | Expected text in viewport | Horizontal overflow | Page errors |
|---|---|---|---|---|
| [catalog-published-desktop.png](catalog-published-desktop.png) | desktop | "Festival demo Etapa I": yes | no | none |
| [catalog-published-mobile.png](catalog-published-mobile.png) | mobile | "Festival demo Etapa I": yes | no | none |
| [catalog-empty-stubbed-desktop.png](catalog-empty-stubbed-desktop.png) | desktop | "Todavía no hay eventos": yes | no | none |
| [catalog-empty-stubbed-mobile.png](catalog-empty-stubbed-mobile.png) | mobile | "Todavía no hay eventos": yes | no | none |

## Limits

- **The empty catalog uses a stubbed API response.** The browser answered `GET /api/v1/events?…` with `{"items": [], "limit": 20, "offset": 0, "total": 0}`, because the local database already has a published event. The screenshots therefore show how the frontend renders an empty response; the backend did not return an empty catalog.
- **This is a smoke-level check of the catalog views only.** It is not a usability or cross-browser audit.
- **These are not the original 2026-11-23 runs.** The historical tasks asked for a visual review when PRs #17 and #20 were opened. Those reviews were not recorded, and this check of the current `main` frontend stands in for them.
