"""Extract the bash blocks of docs/H5-DEMO-GUIA.md verbatim and compose two runs.

Same method as docs/evidencias/2026-12-04-h5-demo-bash-guide/build_runs.py, adapted to Stage II:

zsh run: requirements, secrets, variables, bring-up, smoke, demo steps 5.2-5.5, teardown.
bash run: requirements, secrets, variables, bring-up, smoke, React on 5174 (the Vite line is
backgrounded), the Stage II demo seed and the Chromium UAT (not guide steps: the UAT now covers
Stage II and needs the seed), demo steps 5.2-5.5, teardown, and this run's Vite stopped (by its path).
Only the Vite line is changed (backgrounded); every guide block runs as written.
"""
import re
import sys
from pathlib import Path

guide = Path(sys.argv[1]).read_text(encoding="utf-8")
out = Path(sys.argv[2])
blocks = []
heading = ""
for match in re.finditer(r"^(#{2,3} [^\n]+)$|^ *```bash\n(.*?)^ *```$", guide, re.M | re.S):
    if match.group(1):
        heading = match.group(1)
    else:
        body = "\n".join(line[2:] if line.startswith("  ") else line for line in match.group(2).splitlines())
        blocks.append((heading, body))
for index, (title, _) in enumerate(blocks):
    print(index, title)


def emit(index: int) -> str:
    title, body = blocks[index]
    banner = f"echo; echo '### block {index}: {title}'"
    listing = "cat <<'__BLOCK__'\n" + body + "\n__BLOCK__\necho '---- output'"
    return f"{banner}\n{listing}\n{body}\n"


REACT = 5
SEED_AND_UAT = """echo; echo '### not a guide step: Stage II demo seed (docs/ETAPA-II-DEMO-GUIA.md 5.1), needed by the UAT'
DEMO_ADMIN_PASSWORD=$H3_TEST_PASSWORD docker compose -p $P "${F[@]}" run --rm --no-deps -e DEMO_SEED_PASSWORD -e DEMO_ADMIN_PASSWORD h5-recommendations python -m demo.seed --gateway-url http://h5-gateway:8080 | tail -n 1
echo; echo '### not a guide step: Chromium UAT against React on 5174 (H5_UAT_BASE, script unchanged)'
for i in $(seq 1 60); do curl -fsS -o /dev/null http://127.0.0.1:5174/ && break; sleep 1; done
curl -s -o /dev/null -w 'react 5174: %{http_code}\\n' http://127.0.0.1:5174/
curl -s -o /dev/null -w 'catalog through Vite proxy: %{http_code}\\n' 'http://127.0.0.1:5174/api/v1/events?limit=3&offset=0'
H5_UAT_BASE=http://127.0.0.1:5174 PLAYWRIGHT_BROWSERS_PATH="$PW_BROWSERS" H5_DISPOSABLE_BROWSER_UAT=yes RUNNER_TEMP="$EVIDENCE" "$PW_PYTHON" scripts/h5_react_browser_uat.py
echo "uat exit=$?"
"""
STOP_VITE = """echo; echo '### not a guide step: stop this run'"'"'s Vite (matched by its path in this checkout)'
pkill -f "$PWD/frontend/node_modules/.bin/vite" && echo "vite stopped"
"""


def react_block() -> str:
    title, body = blocks[REACT]
    lines = body.splitlines()
    vite = lines[-1]
    assert vite.startswith("VITE_API_PROXY_TARGET="), vite
    run = "\n".join(lines[:-1]) + f"\n{vite} > \"$VITE_LOG\" 2>&1 &\nVITE_PID=$!\necho \"vite started\"\n"
    banner = f"echo; echo '### block {REACT}: {title} (run from frontend/, Vite backgrounded)'"
    listing = "cat <<'__BLOCK__'\n" + body + "\n__BLOCK__\necho '---- output'"
    return f"{banner}\n{listing}\ncd frontend\n{run}cd ..\n"


demo = [i for i, (t, _) in enumerate(blocks) if t.startswith("### 5.")]
teardown = [i for i, (t, _) in enumerate(blocks) if t.startswith("## 6.")]
setup = [i for i in range(len(blocks)) if i < REACT]
zsh = "\n".join(emit(i) for i in setup + demo + teardown)
bash = "\n".join(
    [*(emit(i) for i in setup), react_block(), SEED_AND_UAT, *(emit(i) for i in demo + teardown), STOP_VITE]
)
(out / "run-zsh.sh").write_text(zsh, encoding="utf-8")
(out / "run-bash.sh").write_text(bash, encoding="utf-8")
print("demo", demo, "teardown", teardown, "setup", setup)
