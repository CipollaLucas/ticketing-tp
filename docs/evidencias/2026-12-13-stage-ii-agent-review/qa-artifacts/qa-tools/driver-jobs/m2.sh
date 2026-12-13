source /tmp/claude-1000/s/257222097916/scratchpad/qa-7f3/tools/env.sh
F=("${F[@]}" -f docker-compose.h5-ollama.yml); export H5_OLLAMA_VOLUME=ollama H5_OLLAMA_MOUNT_MODE=ro
time dc exec -T -e EMBEDDING_TIMEOUT_SECONDS=60 h5-recommendations python -m recommendations_service.reindex; echo "reindex (60 s timeout override) exit=$?"
dc exec -T h5-recommendations python -m recommendations_service.reindex; echo "reindex#2 (default timeout) exit=$?"
docker exec h5-gateway-uat-h5-recommendations-db-1 psql -U h5_recommendations -d h5_recommendations_test -At -c "select model, count(*), min(vector_dims(embedding)), max(vector_dims(embedding)) from event_embeddings group by model"
