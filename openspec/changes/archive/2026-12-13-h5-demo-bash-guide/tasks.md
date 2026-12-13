# Tasks

## 1. Bring-up recipe

- [x] 1.1 Write the bring-up part of `docs/H5-DEMO-GUIA.md`:
  - prerequisites (Docker Compose v2, Node 22, `openssl`, free disk where Docker stores its data);
  - creating `~/.h5-demo.env` once (D2);
  - build, databases, migrations, seeds, services and Gateway, in the order of CI's `h5-gateway-stage-i` job;
  - React on 5174 (D3) and the seeded accounts;
  - teardown.

  Verify by tearing down any running `h5-gateway-uat` project and running each block verbatim in a fresh zsh and a fresh bash shell, on images built from this branch. Expect `/health` 200 through the Gateway, the smoke ending with exit 0, and the catalog loading through React on 5174. Save the logs under `docs/evidencias/2026-12-04-h5-demo-bash-guide/`. Done on #110's code (D7): [`zsh-run.log`](../../../../docs/evidencias/2026-12-04-h5-demo-bash-guide/zsh-run.log) and [`bash-run.log`](../../../../docs/evidencias/2026-12-04-h5-demo-bash-guide/bash-run.log). Health 200, smoke 6 PASS and correlation 5 PASS in both shells; React and the catalog through Vite on 5174: 200. The 5.1 register block, added later, ran in both shells ([`register-role-check.log`](../../../../docs/evidencias/2026-12-04-h5-demo-bash-guide/register-role-check.log)).
- [x] 1.2 Run the Chromium UAT against React on 5174, from a script copy with only `BASE` changed. Verify that every line ends in PASS, and save the screenshots with the evidence. Both PASS lines printed; screenshots in [`h5-browser/`](../../../../docs/evidencias/2026-12-04-h5-demo-bash-guide/h5-browser), copy diff in `uat-copy.diff`.

## 2. Demo script

- [x] 2.1 Write the demo script section (D5, D6): one step per aspect of the challenge, each with its command or screen and the result observed in the rehearsal. Include the gaps (no asynchronous messaging; HTML 504 during an Events outage) and the partial-failure sequence diagram. Verify by running every command of the script against the stack from 1.1 and recording the observed status codes in the evidence. The partial-failure step must show 503 from Ticketing with no new order, and the independent-deployment step must show Events still answering and the stock unchanged. Observed in both shells: catalog 504 in 2.0 s, stock 503, purchase `503 Events unavailable` with the ticket count unchanged; after recovery 201 then 200 replayed, one more ticket; after recreating Ticketing, catalog 200 and stock and tickets unchanged. See the evidence README.
- [x] 2.2 Write the troubleshooting section: the "Set a random …" error, port busy, 502 after a restart, a full disk, and data lost after a database restart. Verify that each fix is a command that appears elsewhere in the guide or was run in 1.1 or 2.1. Fixes ran in [`troubleshooting-check.log`](../../../../docs/evidencias/2026-12-04-h5-demo-bash-guide/troubleshooting-check.log) or come from steps 2 and 3. Exception: `docker builder prune` was not run, because it deletes every project's build cache; only its syntax was checked.

## 3. Links and journal

- [x] 3.1 Link the guide from the README's "Ejecutar H5 como UAT descartable" section and from the top of `docs/ETAPA-I-DEMO-GUIA.md`, and add this change's row to `docs/BITACORA.md`. Verify that the links resolve with `test -f` on each target and that `git diff origin/chore/stage-i-openspec-closure` touches no README line outside the H5 section. Links checked with `test -f` and a relative-link scan of the five changed Markdown files (no broken link). The README diff against #110 is one hunk at line 80, inside the H5 section.

## 4. Validation and pull request

- [x] 4.1 Run `openspec validate h5-demo-bash-guide --strict`. Push `docs/h5-demo-bash-guide` and open the PR against `main`, stacked on #110 (D7). Verify that validation passes and the PR's CI run is green. `openspec validate h5-demo-bash-guide --strict`: valid; `--all --strict`: 25 passed; `--archived`: 22 passed. PR [#116](https://github.com/CipollaLucas/ticketing-tp/pull/116); CI on `0219a18`: [run 47403057300](https://github.com/CipollaLucas/ticketing-tp/actions/runs/47403057300), 12/12 green.

## Workflow follow-up

- When archiving, add one `../` to the evidence links in this file: the archive is one directory deeper.
- Deviation (2026-12-13): #116 was squash-merged (`a347d3c`) by CipollaLucas, who did not author it, before the archive commit was added. GitHub records a COMMENTED review and the merge, not an approving review. This change is archived in the follow-up PR `chore/openspec-archive-stage-ii`, with `validate --all --strict` and `--archived` (2.1.1). The guide was later adapted to Stage II by `stage-ii-recommendations-cache` task 11.8.
- After #110 merges, rebase onto `main` (`git rebase --onto origin/main chore/stage-i-openspec-closure`) and re-run CI. If #115 merged first, resolve the BITACORA row conflict.
