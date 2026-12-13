source /tmp/claude-1000/s/257222097916/scratchpad/qa-7f3/tools/env.sh
export H5_OLLAMA_VOLUME=ollama H5_OLLAMA_MOUNT_MODE=ro; F=("${F[@]}" -f docker-compose.h5-ollama.yml)
dc down --remove-orphans 2>&1 | tail -4
dc ps -a --format "table {{.Service}}\t{{.Status}}"
docker ps -a --filter label=com.docker.compose.project=h5-gateway-uat --format "{{.Names}}" | wc -l
docker network ls --filter label=com.docker.compose.project=h5-gateway-uat -q | wc -l
docker volume inspect -f "{{.Name}} {{.CreatedAt}}" ollama
