cd /tmp/claude-1000/s/257222097916/scratchpad/qa-7f3/snap || exit 99
F=(-f docker-compose.h3-contract.yml -f docker-compose.h4-live.yml -f docker-compose.h5-gateway-preview.yml)
P=h5-gateway-uat
G=http://127.0.0.1:8091/api/v1
dc() { docker compose -p $P "${F[@]}" "$@"; }
A=/tmp/claude-1000/s/257222097916/scratchpad/qa-7f3/art
