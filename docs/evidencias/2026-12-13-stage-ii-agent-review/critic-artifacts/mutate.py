"""Critic mutation runner: copy a service tree, apply one exact-string replacement, run pytest.

Usage: python mutate.py <service_src_dir> <work_dir> <name> <relative_file> <old> <new> [pytest args...]
Prints one line: MUTANT <name> <KILLED|SURVIVED|NOT_APPLIED> <summary>.
"""
import shutil
import subprocess
import sys
from pathlib import Path

src, work, name, rel, old, new, *pytest_args = sys.argv[1:]
dest = Path(work) / name
if dest.exists():
    shutil.rmtree(dest)
shutil.copytree(src, dest, ignore=shutil.ignore_patterns("__pycache__", ".mypy_cache", ".ruff_cache", "*.egg-info"))
target = dest / rel
text = target.read_text()
if text.count(old) != 1:
    print(f"MUTANT {name} NOT_APPLIED occurrences={text.count(old)}")
    sys.exit(0)
target.write_text(text.replace(old, new))
python = Path(sys.executable)
proc = subprocess.run(
    [str(python), "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", *pytest_args],
    cwd=dest, capture_output=True, text=True, timeout=900,
)
tail = [l for l in proc.stdout.splitlines() if l.strip()][-1:] or ["(no output)"]
failed = [l for l in proc.stdout.splitlines() if l.startswith("FAILED")][:2]
state = "KILLED" if proc.returncode != 0 else "SURVIVED"
print(f"MUTANT {name} {state} rc={proc.returncode} :: {tail[0]} :: {' | '.join(failed)}")
(Path(work) / f"{name}.log").write_text(proc.stdout + proc.stderr)
shutil.rmtree(dest)
