#!/bin/bash
# QA driver: holds disposable H5 secrets ONLY in this process's memory (never written to disk),
# executes commands sent through a FIFO, writes stdout/stderr and exit code per job id.
set -u
FIFO="$1"; OUT="$2"; WORK="$3"
export H3_INTERNAL_TOKEN="$(openssl rand -hex 32)"
export H4_SALES_TOKEN="$(openssl rand -hex 32)"
export H5_SIGNALS_TOKEN="$(openssl rand -hex 32)"
export H3_TEST_PASSWORD="$(openssl rand -hex 12)"
export DEMO_SEED_PASSWORD="$(openssl rand -hex 16)"
cd "$WORK"
echo "driver ready pid=$$" > "$OUT/driver.status"
while true; do
  if IFS= read -r line < "$FIFO"; then
    id="${line%%$'\t'*}"; cmd="${line#*$'\t'}"
    [ "$cmd" = "__QUIT__" ] && { echo done > "$OUT/$id.exit"; exit 0; }
    ( bash -c "$cmd" ) > "$OUT/$id.out" 2>&1 < /dev/null
    echo $? > "$OUT/$id.exit.tmp"; mv "$OUT/$id.exit.tmp" "$OUT/$id.exit"
  fi
done
