from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Read from the environment once, at import. A value that fails validation (an unknown
    `CHAT_PROVIDER`, a chat timeout above 30 s) stops the app before it serves: the error names
    the setting and never echoes a secret (the secrets have no validation rule to fail)."""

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
    # Chat (`stage-ii-event-chat` design D13). Off by default: the chat route then answers 404
    # before the bearer.
    chat_enabled: bool = False
    # `ollama` (Ollama's native API), `openai_compat` or `disabled` (CI, the preview overlay).
    chat_provider: Literal["ollama", "openai_compat", "disabled"] = "ollama"
    # `ollama`: the server root; the adapter adds `/api/chat`. `openai_compat`: the API root with
    # its version prefix (`http://h5-ollama:11434/v1`); the adapter adds `/chat/completions`.
    chat_base_url: str = "http://h5-ollama:11434"
    chat_model: str = "gemma4:e4b"
    # `openai_compat` only. A secret: sent only as `Authorization: Bearer`, never logged, masked in
    # any repr; the start log says only whether it is set.
    chat_api_key: SecretStr = SecretStr("")
    # `openai_compat` only: send the strict `response_format` schema. Off for a provider without
    # `json_schema` support; the server-side checks then are the only guard.
    chat_json_schema: bool = True
    # Whole-turn deadline, checked per chunk. At most 30 s, so the service always decides before
    # the Gateway's 35 s chat read timeout (GPU: 10; CPU-only machines: 30).
    chat_timeout_seconds: float = Field(default=10.0, gt=0, le=30)
    # Output cap: `num_predict` on Ollama, `max_tokens` on an OpenAI-compatible API. At least 1,
    # because Ollama reads a negative `num_predict` as "no cap".
    chat_max_tokens: int = Field(default=256, ge=1)
    chat_max_concurrent: int = Field(default=2, ge=1)
    # The size of the page of events the model sees.
    chat_page_size: int = Field(default=5, ge=1, le=10)
    # Messages per customer per fixed window.
    chat_rate_limit: int = Field(default=20, ge=1)
    chat_rate_window_seconds: int = Field(default=600, ge=1)
    # `ollama` only. The same `num_ctx` in every call and in the warm-up: a change reloads the model.
    chat_keep_alive: str = "30m"
    chat_num_ctx: int = Field(default=4096, ge=1)
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
