#!/usr/bin/env bash
# Runs each F-001 race test N times on the real code and each lock mutant.
set -u
R=/tmp/claude-1000/s/932520922685/scratchpad/rereview-critic
source $R/venv/bin/activate
export DATABASE_URL=postgresql+psycopg://postgres:critic-only@127.0.0.1:55491/postgres
export TEST_POSTGRES_URL=$DATABASE_URL
N=${N:-10}
T1=tests/test_purchase_postgres.py::test_purchase_holds_same_gate_lock_until_commit_before_close
T2=tests/test_purchase_postgres.py::test_purchase_commits_first_no_sales_close_refuses_and_keeps_gate_open
T3=tests/test_zone_publish_race_postgres.py::test_gate_open_wins_over_zone_creation_without_reset
for tree in real:$R/src/services/ticketing gate:$R/mut-gate/ticketing zone:$R/mut-zone/ticketing; do
  name=${tree%%:*}; dir=${tree#*:}
  cd "$dir"
  for t in $T1 $T2 $T3; do
    pass=0; fail=0
    for i in $(seq 1 $N); do
      out=$(pytest -q -p no:cacheprovider "$t" 2>&1); rc=$?
      if [ $rc -eq 0 ]; then pass=$((pass+1)); else fail=$((fail+1)); echo "$out" > "$R/artifacts/fail-$name-$(basename ${t##*::})-$i.log"; fi
    done
    echo "$name ${t##*::} pass=$pass fail=$fail"
  done
done
