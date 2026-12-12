"""Independent Recommendations service; routes arrive with later units."""

from fastapi import FastAPI

from recommendations_service.http_audit import install_http_audit

app = FastAPI(title="Recommendations Service", version="0.1.0")
install_http_audit(app)


@app.get("/health")
def health():
    return {"status": "ok"}
