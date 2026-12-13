source /tmp/claude-1000/s/257222097916/scratchpad/qa-7f3/tools/env.sh
F=("${F[@]}" -f docker-compose.h5-ollama.yml); export H5_OLLAMA_VOLUME=ollama H5_OLLAMA_MOUNT_MODE=ro
H5_EXPECT_SEMANTIC=ok H5_TRACE_COLD_WAIT_SECONDS=61 dc run --rm --no-deps h5-recommendations-smoke > $A/h5-recs-smoke-ollama.log 2>&1; echo "stage-II smoke (ollama) exit=$?"; grep -E "^(FAIL|H5_)" $A/h5-recs-smoke-ollama.log; tail -n 3 $A/h5-recs-smoke-ollama.log
