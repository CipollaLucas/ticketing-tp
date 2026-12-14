"""The pure core cannot import frameworks, ORMs, HTTP clients or outer layers."""

import ast
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1] / "recommendations_service"
DOMAIN = PACKAGE / "domain"

FORBIDDEN_LIBRARIES = (
    "fastapi",
    "starlette",
    "uvicorn",
    "pydantic",
    "pydantic_settings",
    "sqlalchemy",
    "alembic",
    "psycopg",
    "pgvector",
    "redis",
    "httpx",
    "requests",
    "aiohttp",
    "urllib3",
    "urllib.request",
    "http.client",
)
OUTER_LAYERS = (
    "adapters",
    "application",
    "http",
    "http_audit",
    "http_chat_stream",
    "settings",
    "main",
    "reindex",
    "chat_warmup",
)


def _matches(name: str, prefixes: tuple[str, ...]) -> bool:
    return any(name == prefix or name.startswith(prefix + ".") for prefix in prefixes)


def _is_outer_layer(name: str) -> bool:
    prefix = "recommendations_service."
    return name.startswith(prefix) and _matches(name.removeprefix(prefix), OUTER_LAYERS)


def forbidden_imports(source: str) -> list[str]:
    """Return every imported module name that the domain layer must not depend on."""
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if node.level:
                # A relative import: `from . import adapters` or `from ..settings import x`.
                names = [module] if module else [alias.name for alias in node.names]
                found += [n for n in names if _matches(n, OUTER_LAYERS)]
                continue
            # `from urllib import request` imports the submodule `urllib.request`.
            names = [module, *(f"{module}.{alias.name}" for alias in node.names)]
        else:
            continue
        found += [n for n in names if _matches(n, FORBIDDEN_LIBRARIES) or _is_outer_layer(n)]
    return found


def test_domain_package_exists():
    assert (DOMAIN / "__init__.py").is_file()


def test_domain_has_no_framework_orm_or_http_imports():
    for path in sorted(DOMAIN.rglob("*.py")):
        assert forbidden_imports(path.read_text()) == [], path.name


def test_detector_flags_frameworks_orms_http_and_outer_layers():
    for source in (
        "import fastapi",
        "from fastapi import APIRouter",
        "from sqlalchemy.orm import Session",
        "import psycopg",
        "from pgvector.sqlalchemy import Vector",
        "import redis",
        "import httpx",
        "from pydantic import BaseModel",
        "from urllib.request import urlopen",
        "from urllib import request",
        "from http import client",
        "import urllib.request",
        "import http.client",
        "from recommendations_service.adapters import pg_store",
        "from recommendations_service.settings import settings",
        "from recommendations_service.chat_warmup import run",
        "from recommendations_service.http_chat_stream import sse_frame",
        "from recommendations_service import adapters",
        "from ..adapters import pg_store",
        "from .. import settings",
    ):
        assert forbidden_imports(source), source


def test_detector_allows_pure_imports():
    source = (
        "import math\nimport numpy as np\nfrom dataclasses import dataclass\n"
        "from urllib import parse\nfrom http import HTTPStatus\n"
    )
    assert forbidden_imports(source) == []
