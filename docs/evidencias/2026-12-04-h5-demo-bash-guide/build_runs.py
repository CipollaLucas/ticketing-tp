"""Extract the bash blocks of docs/H5-DEMO-GUIA.md verbatim and compose two runs.

zsh run: requirements, secrets, variables, bring-up, smoke, demo steps 5.2-5.5, teardown.
bash run: requirements, secrets, variables, bring-up, smoke, React on 5174 (the Vite line is
backgrounded), the Chromium UAT copy, demo steps 5.2-5.5; the stack stays up.
Only the Vite line is changed (backgrounded); every other block runs as written.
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
UAT = """echo; echo '### UAT: Chromium against React on 5174 (script copy, only BASE changed)'
for i in $(seq 1 60); do curl -fsS -o /dev/null http://127.0.0.1:5174/ && break; sleep 1; done
curl -s -o /dev/null -w 'react 5174: %{http_code}\\n' http://127.0.0.1:5174/
curl -s -o /dev/null -w 'catalog through Vite proxy: %{http_code}\\n' 'http://127.0.0.1:5174/api/v1/events?limit=1&offset=0'
PLAYWRIGHT_BROWSERS_PATH="$PW_BROWSERS" H5_DISPOSABLE_BROWSER_UAT=yes RUNNER_TEMP="$EVIDENCE" "$PW_PYTHON" "$UAT_COPY"
"""

def react_block() -> str:
    title, body = blocks[REACT]
    lines = body.splitlines()
    vite = lines[-1]
    assert vite.startswith("VITE_API_PROXY_TARGET="), vite
    run = "\n".join(lines[:-1]) + f"\n{vite} > \"$VITE_LOG\" 2>&1 &\necho \"vite pid $!\"\n"
    banner = f"echo; echo '### block {REACT}: {title} (run from frontend/, Vite backgrounded)'"
    listing = "cat <<'__BLOCK__'\n" + body + "\n__BLOCK__\necho '---- output'"
    return f"{banner}\n{listing}\ncd frontend\n{run}cd ..\n"

demo = [i for i, (t, _) in enumerate(blocks) if t.startswith("### 5.")]
teardown = [i for i, (t, _) in enumerate(blocks) if t.startswith("## 6.")]
setup = [i for i in range(len(blocks)) if i < REACT]
zsh = "\n".join(emit(i) for i in setup + demo + teardown)
bash = "\n".join([*(emit(i) for i in setup), react_block(), UAT, *(emit(i) for i in demo)])
(out / "run-zsh.sh").write_text(zsh, encoding="utf-8")
(out / "run-bash.sh").write_text(bash, encoding="utf-8")
print("demo", demo, "teardown", teardown, "setup", setup)
