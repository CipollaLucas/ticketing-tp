"""Independent Recommendations service: `/health`, and the routes of `http.py`."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError

from recommendations_service.composition import ensure_services
from recommendations_service.http import router, validation_error_handler
from recommendations_service.http_audit import install_http_audit
from recommendations_service.settings import Settings
from recommendations_service.settings import settings as default_settings


def create_app(settings: Settings | None = None) -> FastAPI:
    config = settings or default_settings

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        # Built here so a bad configuration stops the app at startup. Nothing connects yet.
        services = ensure_services(app.state, config)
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
        return {"status": "ok"}

    return app


app = create_app()
