source /tmp/claude-1000/s/257222097916/scratchpad/tools/env.sh
dc run --rm --no-deps h5-gateway-smoke > $A/h5-smoke.log 2>&1; echo "stage-I smoke exit=$?"; tail -n 3 $A/h5-smoke.log
H5_TRACE_COLD_WAIT_SECONDS=61 dc run --rm --no-deps h5-recommendations-smoke > $A/h5-recs-smoke.log 2>&1; echo "stage-II smoke exit=$?"; tail -n 3 $A/h5-recs-smoke.log
python3 scripts/verify_h5_correlation.py $P $A/h5-smoke.log $A/h5-recs-smoke.log; echo "correlation exit=$?"
