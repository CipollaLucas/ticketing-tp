source /tmp/claude-1000/s/257222097916/scratchpad/qa-7f3/tools/env.sh
dc run --rm --no-deps h5-gateway-smoke > $A/h5-smoke-r2.log 2>&1; echo "stage-I smoke exit=$?"; tail -n 3 $A/h5-smoke-r2.log
H5_TRACE_COLD_WAIT_SECONDS=61 dc run --rm --no-deps h5-recommendations-smoke > $A/h5-recs-smoke-r2.log 2>&1; echo "stage-II smoke exit=$?"; tail -n 3 $A/h5-recs-smoke-r2.log
python3 scripts/verify_h5_correlation.py $P $A/h5-smoke-r2.log $A/h5-recs-smoke-r2.log > $A/step09-correlation-r2.log 2>&1; echo "correlation exit=$?"; tail -n 2 $A/step09-correlation-r2.log
H5_DISPOSABLE_UAT=yes python3 scripts/verify_stage_ii_faults.py > $A/step09-faults-r2.log 2>&1; echo "faults exit=$?"; tail -n 1 $A/step09-faults-r2.log; grep -c "^PASS" $A/step09-faults-r2.log
