source /tmp/claude-1000/s/257222097916/scratchpad/tools/env.sh
set -e
dc up -d --wait h3-identity-db h3-events-db h4-ticketing-db h5-recommendations-db h5-redis 2>&1 | tail -6
for s in h3-identity h3-events h4-ticketing; do
  dc run --rm --no-deps $s alembic upgrade head 2>&1 | tail -2
done
dc run --rm --no-deps h3-identity python -m identity.h3_contract_seed 2>&1 | tail -2
dc run --rm --no-deps h3-identity python -m identity.h5_admin_seed 2>&1 | tail -2
dc up -d --wait h3-identity h3-events h4-ticketing h5-recommendations h5-gateway 2>&1 | tail -8
curl -s http://127.0.0.1:8091/health; echo
dc ps --format "table {{.Service}}\t{{.Status}}"
dc exec -T h5-recommendations alembic current
