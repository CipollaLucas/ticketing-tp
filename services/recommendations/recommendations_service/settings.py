from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = (
        "postgresql+psycopg://recommendations:local-recommendations-only"
        "@recommendations-db:5432/recommendations"
    )
    redis_url: str = ""
    identity_service_url: str = "http://identity:8001"
    events_service_url: str = "http://events:8002"
    ticketing_service_url: str = "http://ticketing:8003"
    upstream_timeout_seconds: float = 2.0
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
