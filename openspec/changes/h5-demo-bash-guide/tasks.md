# Tasks

## 1. Bring-up recipe

- [ ] 1.1 Write the bring-up part of `docs/H5-DEMO-GUIA.md`:
  - prerequisites (Docker Compose v2, Node 22, `openssl`, free disk where Docker stores its data);
  - creating `~/.h5-demo.env` once (D2);
  - build, databases, migrations, seeds, services and Gateway, in the order of CI's `h5-gateway-stage-i` job;
  - React on 5174 (D3) and the seeded accounts;
  - teardown.

  Verify by tearing down any running `h5-gateway-uat` project and running each block verbatim in a fresh zsh and a fresh bash shell, on images built from this branch. Expect `/health` 200 through the Gateway, the smoke ending with exit 0, and the catalog loading through React on 5174. Save the logs under `docs/evidencias/2026-12-04-h5-demo-bash-guide/`.
- [ ] 1.2 Run the Chromium UAT against React on 5174, from a script copy with only `BASE` changed. Verify that every line ends in PASS, and save the screenshots with the evidence.

## 2. Demo script

- [ ] 2.1 Write the demo script section (D5, D6): one step per aspect of the challenge, each with its command or screen and the result observed in the rehearsal. Include the gaps (no asynchronous messaging; HTML 504 during an Events outage) and the partial-failure sequence diagram. Verify by running every command of the script against the stack from 1.1 and recording the observed status codes in the evidence. The partial-failure step must show 503 from Ticketing with no new order, and the independent-deployment step must show Events still answering and the stock unchanged.
- [ ] 2.2 Write the troubleshooting section: the "Set a random …" error, port busy, 502 after a restart, a full disk, and data lost after a database restart. Verify that each fix is a command that appears elsewhere in the guide or was run in 1.1 or 2.1.

## 3. Links and journal

- [ ] 3.1 Link the guide from the README's "Ejecutar H5 como UAT descartable" section and from the top of `docs/ETAPA-I-DEMO-GUIA.md`, and add this change's row to `docs/BITACORA.md`. Verify that the links resolve with `test -f` on each target and that `git diff origin/main` touches no README line outside the H5 section.

## 4. Validation and pull request

- [ ] 4.1 Run `openspec validate h5-demo-bash-guide --strict`. Push `docs/h5-demo-bash-guide` and open the PR against `main`. Verify that validation passes and the PR's CI run is green.

## Workflow follow-up

- After the PR is approved and CI is green, archive this change as the last commit (`openspec archive h5-demo-bash-guide --yes`), re-validate and push.
- If #110 merges first, rebase onto `main` and resolve the BITACORA row conflict.
