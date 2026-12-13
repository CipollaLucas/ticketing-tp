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
    identity_service_url: str = "http://identity:8001"
    events_service_url: str = "http://events:8002"
    ticketing_service_url: str = "http://ticketing:8003"
    upstream_timeout_seconds: float = 2.0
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
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
