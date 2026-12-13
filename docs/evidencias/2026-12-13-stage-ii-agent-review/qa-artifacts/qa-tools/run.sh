#!/bin/bash
S=/tmp/claude-1000/s/257222097916/scratchpad; Q=$S/qa-7f3
id="$1"; shift
rm -f "$S/drv/out/$id.exit" "$S/drv/out/$id.out"
printf '%s\n' "source $Q/tools/env.sh" "$*" > "$S/drv/jobs/$id.sh"
printf '%s\t%s\n' "$id" "bash $S/drv/jobs/$id.sh" > "$S/drv/fifo"
while [ ! -f "$S/drv/out/$id.exit" ]; do sleep 1; done
cat "$S/drv/out/$id.out"; echo "[exit=$(cat $S/drv/out/$id.exit)]"
