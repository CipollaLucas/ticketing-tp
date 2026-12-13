#!/usr/bin/env bash
# Real code: 4 parallel workers x 10 runs of the two race files, with CPU burners saturating every core.
R=/tmp/claude-1000/s/932520922685/scratchpad/rereview-critic
source $R/venv/bin/activate
export DATABASE_URL=postgresql+psycopg://postgres:critic-only@127.0.0.1:55491/postgres TEST_POSTGRES_URL=$DATABASE_URL
burners=(); for c in $(seq 1 $(nproc)); do python3 -c 'while True: pass' & burners+=($!); done
cd $R/src/services/ticketing
for w in 1 2 3 4; do (p=0; f=0; for i in $(seq 1 10); do if pytest -q -p no:cacheprovider tests/test_purchase_postgres.py::test_purchase_holds_same_gate_lock_until_commit_before_close tests/test_purchase_postgres.py::test_purchase_commits_first_no_sales_close_refuses_and_keeps_gate_open tests/test_zone_publish_race_postgres.py > $R/artifacts/stress-w$w-$i.log 2>&1; then p=$((p+1)); rm $R/artifacts/stress-w$w-$i.log; else f=$((f+1)); fi; done; echo "worker $w: pass=$p fail=$f (3 race tests per run)") & done
wait $(jobs -p | grep -v -F "$(printf '%s\n' "${burners[@]}")") 2>/dev/null
kill "${burners[@]}"
