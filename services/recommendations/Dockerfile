FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml .
COPY recommendations_service ./recommendations_service
RUN pip install --no-cache-dir -e '.[dev]'
COPY alembic.ini .
COPY alembic ./alembic
COPY tests ./tests
# The demo seed and the smoke that uses it (task 7.4); the service itself never imports them.
COPY demo ./demo
COPY h5_recommendations_smoke.py .
# The offline hit-rate evaluation (task 10.1); its tests import it.
COPY evaluate.py .
EXPOSE 8004
CMD ["uvicorn", "recommendations_service.main:app", "--host", "0.0.0.0", "--port", "8004"]
