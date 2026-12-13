from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = (
        "postgresql+psycopg://recommendations:local-recommendations-only"
        "@recommendations-db:5432/recommendations"
    )
    # Empty means no distributed cache (the null cache). The URL may hold a password: it is a
    # secret, never logged. The timeout is both the connect and the read timeout (design D9).
    redis_url: str = ""
    redis_socket_timeout: float = 0.2
    # Seconds libpq waits to connect to PostgreSQL (whole seconds). It bounds `/ready` and any
    # request when the database accepts connections but does not answer.
    database_connect_timeout_seconds: int = 2
    identity_service_url: str = "http://identity:8001"
    events_service_url: str = "http://events:8002"
    ticketing_service_url: str = "http://ticketing:8003"
    upstream_timeout_seconds: float = 2.0
    # Overall deadline of `GET /api/v1/me/recommendations` (hardening point 5). The Gateway stops
    # waiting after 5 s (`proxy_read_timeout`), so this stays below it: when it passes, the calls
    # still to be made count as timed out and the answer degrades (or is the spec's 503 when no
    # catalog exists) instead of the Gateway returning 504. Zero or less turns it off.
    request_deadline_seconds: float = 4.0
    # Service credentials (design D2, D3). Empty means "not configured": the adapters then
    # report unavailable without calling. Never put real values in defaults or in logs.
    identity_service_token: str = ""
    recommendations_internal_token: str = ""
    # Embedding provider (design D5): "openai-compatible" or "disabled" (CI, no model).
    embedding_provider: str = "disabled"
    embedding_base_url: str = "http://h5-ollama:11434/v1"
    embedding_model: str = "embeddinggemma:300m"
    embedding_dimensions: int = 768
    embedding_api_key: str = ""
    embedding_timeout_seconds: float = 3.0
    # Timeout of the single embedding request sent in the background at start (hardening point 4):
    # a cold GPU model takes about 26 s to answer, so it is far longer than the per-request one.
    # Zero or less turns the warm-up off; it never applies to a user request.
    embedding_warmup_timeout_seconds: float = 60.0
    # Timeout of each embedding request sent by `python -m recommendations_service.reindex`. The
    # per-request 3 s limit is too short for a batch of up to 64 documents on a loaded CPU, so
    # every batch would time out and nothing would be stored. It applies to the reindex command
    # only; a user request keeps `embedding_timeout_seconds`.
    embedding_reindex_timeout_seconds: float = 60.0
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
