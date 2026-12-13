source /tmp/claude-1000/s/257222097916/scratchpad/tools/env.sh
H5_DISPOSABLE_UAT=yes python3 scripts/verify_stage_ii_faults.py > $A/step09-faults.log 2>&1; echo "faults exit=$?"; tail -n 12 $A/step09-faults.log; grep -c "^PASS" $A/step09-faults.log; grep -E "^(FAIL|ERROR)" $A/step09-faults.log
