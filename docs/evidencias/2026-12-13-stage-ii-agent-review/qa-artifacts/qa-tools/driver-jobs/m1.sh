source /tmp/claude-1000/s/257222097916/scratchpad/qa-7f3/tools/env.sh
export H5_OLLAMA_VOLUME=ollama H5_OLLAMA_MOUNT_MODE=ro
F=("${F[@]}" -f docker-compose.h5-ollama.yml)
dc config -q && echo "compose ok (CPU overlay)"
docker compose -p $P "${F[@]}" -f docker-compose.h5-ollama-gpu.yml config -q && echo "compose ok (CPU + GPU overlay, config only)"
dc config | grep -A3 "h5-ollama-models\|/root/.ollama" | head -12
dc up -d --wait h5-ollama h5-recommendations h5-gateway 2>&1 | tail -8
dc ps --format "table {{.Service}}\t{{.Status}}"
dc exec -T h5-ollama ollama list
docker inspect -f "{{range .Mounts}}{{.Name}} {{.Destination}} RW={{.RW}}{{end}}" h5-gateway-uat-h5-ollama-1
dc exec -T h5-recommendations python -m recommendations_service.reindex; echo "reindex exit=$?"
dc exec -T h5-recommendations python -m recommendations_service.reindex; echo "reindex#2 exit=$?"
