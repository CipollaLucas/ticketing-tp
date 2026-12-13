source /tmp/claude-1000/s/257222097916/scratchpad/tools/env.sh
DEMO_ADMIN_PASSWORD=$H3_TEST_PASSWORD dc run --rm --no-deps -e DEMO_SEED_PASSWORD -e DEMO_ADMIN_PASSWORD h5-recommendations python -m demo.seed --gateway-url http://h5-gateway:8080 > $A/step05-seed-full.log 2>&1; echo "seed exit=$?"; tail -n 4 $A/step05-seed-full.log; wc -l < $A/step05-seed-full.log
DEMO_ADMIN_PASSWORD=$H3_TEST_PASSWORD dc run --rm --no-deps -e DEMO_SEED_PASSWORD -e DEMO_ADMIN_PASSWORD h5-recommendations python -m demo.seed --gateway-url http://h5-gateway:8080 2>&1 | tail -n 1
dc exec -T h5-recommendations python -m recommendations_service.reindex; echo "reindex exit=$?"
