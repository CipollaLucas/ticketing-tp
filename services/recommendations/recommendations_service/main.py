"""Independent Recommendations service: `/health`, `/ready`, and the routes of `http.py`."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from recommendations_service.composition import Services, ensure_services, get_services
from recommendations_service.domain.embedding import EmbeddingPort
from recommendations_service.http import router, validation_error_handler
from recommendations_service.http_audit import install_http_audit
from recommendations_service.settings import Settings
from recommendations_service.settings import settings as default_settings
from recommendations_service.warmup import start_warmup


def create_app(
    settings: Settings | None = None, warmup_port: EmbeddingPort | None = None
) -> FastAPI:
    """`warmup_port` replaces the provider the start-up warm-up would build (tests)."""
    config = settings or default_settings

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        # Built here so a bad configuration stops the app at startup. Nothing connects yet.
        services = ensure_services(app.state, config)
        start_warmup(config, port=warmup_port)  # background; never blocks the startup
        try:
            yield
        finally:
            services.close()

    app = FastAPI(title="Recommendations Service", version="0.1.0", lifespan=lifespan)
    app.state.settings = config
    install_http_audit(app)
    app.add_exception_handler(RequestValidationError, validation_error_handler)  # type: ignore[arg-type]
    app.include_router(router)

    @app.get("/health")
    def health():
        """Liveness: the process answers. It checks no dependency, so Compose and the CI smoke
        can use it; `/ready` is the readiness check."""
        return {"status": "ok"}

    @app.get("/ready")
    def ready(services: Annotated[Services, Depends(get_services)]) -> JSONResponse:
        """Readiness: PostgreSQL answers `SELECT 1`. Redis is optional and only reported."""
        database = services.database_ready()
        body = {
            "status": "ok" if database else "unavailable",
            "database": "ok" if database else "unavailable",
            "cache": services.cache_state(),
        }
        return JSONResponse(
            body, status_code=200 if database else 503, headers={"Cache-Control": "no-store"}
        )

    return app


app = create_app()
