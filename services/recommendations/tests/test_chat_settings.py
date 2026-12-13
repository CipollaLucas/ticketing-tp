"""The `chat_*` settings of `stage-ii-event-chat` design D13 (validated at start), `build_chat_port`
and `Services.chat`.

A bad value stops the app: `Settings()` raises when the module is imported, so uvicorn never
serves. The error names the setting and never repeats a secret.
"""

import logging
import os
import secrets
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import SecretStr, ValidationError

from recommendations_service import composition
from recommendations_service.adapters.chat_ollama import DisabledChat, OllamaChat
from recommendations_service.composition import Services, build_chat_port, build_services
from recommendations_service.settings import Settings

SERVICE_ROOT = Path(__file__).resolve().parents[1]
CHAT_ENV = [
    "CHAT_ENABLED",
    "CHAT_PROVIDER",
    "CHAT_BASE_URL",
    "CHAT_MODEL",
    "CHAT_API_KEY",
    "CHAT_JSON_SCHEMA",
    "CHAT_TIMEOUT_SECONDS",
    "CHAT_MAX_TOKENS",
    "CHAT_MAX_CONCURRENT",
    "CHAT_PAGE_SIZE",
    "CHAT_RATE_LIMIT",
    "CHAT_RATE_WINDOW_SECONDS",
    "CHAT_KEEP_ALIVE",
    "CHAT_NUM_CTX",
]


@pytest.fixture(autouse=True)
def no_chat_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in CHAT_ENV:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def secret_key() -> str:
    return "sk-test-" + secrets.token_hex(16)  # generated here, never written anywhere


@pytest.fixture
def chat_logs(caplog: pytest.LogCaptureFixture) -> pytest.LogCaptureFixture:
    caplog.set_level(logging.DEBUG)
    return caplog


# --------------------------------------------------------------------------- settings


def test_the_defaults_are_the_design_table():
    settings = Settings()

    assert settings.chat_enabled is False
    assert settings.chat_provider == "ollama"
    assert settings.chat_base_url == "http://h5-ollama:11434"
    assert settings.chat_model == "gemma4:e4b"
    assert settings.chat_api_key.get_secret_value() == ""
    assert settings.chat_json_schema is True
    assert settings.chat_timeout_seconds == 10
    assert settings.chat_max_tokens == 256
    assert settings.chat_max_concurrent == 2
    assert settings.chat_page_size == 5
    assert settings.chat_rate_limit == 20
    assert settings.chat_rate_window_seconds == 600
    assert settings.chat_keep_alive == "30m"
    assert settings.chat_num_ctx == 4096


def test_the_settings_are_read_from_the_environment(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("CHAT_ENABLED", "true")
    monkeypatch.setenv("CHAT_PROVIDER", "openai_compat")
    monkeypatch.setenv("CHAT_BASE_URL", "http://h5-ollama:11434/v1")
    monkeypatch.setenv("CHAT_JSON_SCHEMA", "false")
    monkeypatch.setenv("CHAT_TIMEOUT_SECONDS", "30")
    monkeypatch.setenv("CHAT_PAGE_SIZE", "10")

    settings = Settings()

    assert settings.chat_enabled is True
    assert settings.chat_provider == "openai_compat"
    assert settings.chat_base_url == "http://h5-ollama:11434/v1"
    assert settings.chat_json_schema is False
    assert settings.chat_timeout_seconds == 30
    assert settings.chat_page_size == 10


@pytest.mark.parametrize("provider", ["ollama", "openai_compat", "disabled"])
def test_the_three_providers_are_accepted(provider):
    assert Settings(chat_provider=provider).chat_provider == provider


@pytest.mark.parametrize("provider", ["openai", "Ollama", "openai-compatible", ""])
def test_an_unknown_provider_is_refused_naming_the_setting_without_the_key(
    provider, monkeypatch: pytest.MonkeyPatch, secret_key: str
):
    monkeypatch.setenv("CHAT_PROVIDER", provider)
    monkeypatch.setenv("CHAT_API_KEY", secret_key)

    with pytest.raises(ValidationError) as raised:
        Settings()

    assert "chat_provider" in str(raised.value)
    assert secret_key not in str(raised.value)
    assert secret_key not in repr(raised.value)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("CHAT_TIMEOUT_SECONDS", "40"),
        ("CHAT_TIMEOUT_SECONDS", "30.5"),
        ("CHAT_TIMEOUT_SECONDS", "0"),
        ("CHAT_TIMEOUT_SECONDS", "-1"),
        ("CHAT_TIMEOUT_SECONDS", "nan"),
        ("CHAT_PAGE_SIZE", "0"),
        ("CHAT_PAGE_SIZE", "11"),
        ("CHAT_MAX_CONCURRENT", "0"),
        ("CHAT_RATE_LIMIT", "0"),
        ("CHAT_RATE_WINDOW_SECONDS", "0"),
        ("CHAT_MAX_TOKENS", "0"),
        ("CHAT_MAX_TOKENS", "-1"),
        ("CHAT_NUM_CTX", "0"),
        ("CHAT_ENABLED", "maybe"),
        ("CHAT_JSON_SCHEMA", "maybe"),
    ],
)
def test_a_value_out_of_range_is_refused_naming_the_setting_without_the_key(
    name, value, monkeypatch: pytest.MonkeyPatch, secret_key: str
):
    monkeypatch.setenv(name, value)
    monkeypatch.setenv("CHAT_API_KEY", secret_key)

    with pytest.raises(ValidationError) as raised:
        Settings()

    assert name.lower() in str(raised.value)
    assert secret_key not in str(raised.value)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("chat_timeout_seconds", 30),
        ("chat_timeout_seconds", 0.5),
        ("chat_page_size", 1),
        ("chat_page_size", 10),
        ("chat_max_concurrent", 1),
        ("chat_rate_limit", 1),
        ("chat_rate_window_seconds", 1),
    ],
)
def test_the_edges_of_each_range_are_accepted(field, value):
    assert getattr(Settings(**{field: value}), field) == value


def test_the_api_key_is_masked_in_the_settings_repr(secret_key: str):
    settings = Settings(chat_api_key=SecretStr(secret_key))
    assert settings.chat_api_key.get_secret_value() == secret_key
    assert secret_key not in repr(settings)
    assert secret_key not in str(settings)


@pytest.mark.parametrize(
    "env",
    [
        {"CHAT_PROVIDER": "openai"},
        {"CHAT_TIMEOUT_SECONDS": "40"},
    ],
)
def test_the_app_refuses_to_start_naming_the_setting_without_printing_the_key(env, secret_key):
    """What uvicorn does: import the app module. The settings fail before anything is served."""
    process_env = {k: v for k, v in os.environ.items() if not k.startswith("CHAT_")}
    process_env.update(env, CHAT_API_KEY=secret_key)

    result = subprocess.run(
        [sys.executable, "-c", "import recommendations_service.main"],
        check=False,
        cwd=SERVICE_ROOT,
        env=process_env,
        capture_output=True,
        text=True,
        timeout=60,
    )

    assert result.returncode != 0
    (name,) = env
    assert name.lower() in result.stderr
    assert secret_key not in result.stdout + result.stderr


# --------------------------------------------------------------------------- composition


def test_the_default_provider_is_the_platform_ollama_native_api(chat_logs):
    port = build_chat_port(Settings())

    assert isinstance(port, OllamaChat)
    assert port.url == "http://h5-ollama:11434/api/chat"
    assert "chat provider=ollama model=gemma4:e4b base_url_host=h5-ollama" in chat_logs.text


def test_the_disabled_provider_calls_nothing(chat_logs):
    port = build_chat_port(Settings(chat_provider="disabled"))

    assert isinstance(port, DisabledChat)
    assert port.enabled is False
    assert "chat provider=disabled" in chat_logs.text


def test_the_ollama_port_uses_keep_alive_num_ctx_and_the_base_url():
    port = build_chat_port(
        Settings(chat_base_url="http://gpu-box:11434/", chat_keep_alive="60m", chat_num_ctx=2048)
    )
    assert isinstance(port, OllamaChat)
    assert port.url == "http://gpu-box:11434/api/chat"


@pytest.mark.parametrize(
    "url",
    [
        "h5-ollama:11434",
        "ftp://h5-ollama:11434",
        "http://",
        "http://user:hunter2-secret@[::1:11434",
        "http://user:hunter2-secret@host:notaport",
    ],
)
def test_a_bad_base_url_stops_the_composition_without_repeating_it(url, chat_logs):
    with pytest.raises(ValueError) as raised:
        build_chat_port(Settings(chat_base_url=url))
    assert "CHAT_BASE_URL" in str(raised.value)
    assert url not in str(raised.value)
    assert "hunter2" not in str(raised.value) and "hunter2" not in chat_logs.text
    assert raised.value.__cause__ is None


def test_a_disabled_provider_does_not_need_a_valid_base_url():
    assert isinstance(build_chat_port(Settings(chat_provider="disabled", chat_base_url="x")),
                      DisabledChat)


def test_services_default_to_the_disabled_chat():
    services = Services(recommend=None, read_preferences=None, save_preferences=None)  # type: ignore[arg-type]
    assert isinstance(services.chat, DisabledChat)


def test_build_services_builds_the_configured_chat_port(monkeypatch: pytest.MonkeyPatch):
    built: list[Settings] = []

    def fake_build(settings: Settings) -> DisabledChat:
        built.append(settings)
        return DisabledChat()

    monkeypatch.setattr(composition, "build_chat_port", fake_build)
    settings = Settings(chat_provider="disabled")
    services = build_services(settings)
    try:
        assert built == [settings]
        assert isinstance(services.chat, DisabledChat)
    finally:
        services.close()


def test_build_services_gives_the_ollama_port_by_default():
    services = build_services(Settings())
    try:
        assert isinstance(services.chat, OllamaChat)
    finally:
        services.close()


def test_a_bad_base_url_stops_build_services_and_releases_the_engine(
    monkeypatch: pytest.MonkeyPatch,
):
    disposed: list[bool] = []
    real_build_engine = composition.build_engine

    def tracking_engine(settings: Settings):
        engine = real_build_engine(settings)
        real_dispose = engine.dispose

        def dispose() -> None:
            disposed.append(True)
            real_dispose()

        monkeypatch.setattr(engine, "dispose", dispose)
        return engine

    monkeypatch.setattr(composition, "build_engine", tracking_engine)
    with pytest.raises(ValueError):
        build_services(Settings(chat_base_url="ftp://nope"))
    assert disposed == [True]


# --------------------------------------------------------------------------- the chat use case


def test_build_services_builds_the_chat_turn_from_the_settings(monkeypatch: pytest.MonkeyPatch):
    built: dict[str, dict] = {}

    def capture(name: str, real):
        def build(*args, **kwargs):
            built[name] = kwargs
            return real(*args, **kwargs)

        return build

    monkeypatch.setattr(composition, "AnswerChat", capture("chat", composition.AnswerChat))
    monkeypatch.setattr(
        composition, "ChatRateLimiter", capture("limiter", composition.ChatRateLimiter)
    )
    settings = Settings(
        chat_enabled=True,
        chat_provider="disabled",
        chat_page_size=7,
        chat_max_tokens=99,
        chat_timeout_seconds=12.5,
        chat_max_concurrent=3,
        chat_rate_limit=5,
        chat_rate_window_seconds=60,
    )
    services = build_services(settings)
    try:
        assert services.answer_chat is not None
        chat = built["chat"]
        assert chat["chat"] is services.chat
        assert chat["recommend"] is services.recommend
        assert (chat["page_size"], chat["max_tokens"]) == (7, 99)
        assert (chat["timeout_seconds"], chat["max_concurrent"]) == (12.5, 3)
        assert built["limiter"] == {"limit": 5, "window_seconds": 60}
    finally:
        services.close()


@pytest.mark.parametrize(
    "workers, enabled, warned",
    [("4", True, True), ("1", True, False), (None, True, False), ("x", True, False),
     ("4", False, False)],
)  # fmt: skip
def test_several_workers_are_logged_because_each_counts_in_process(
    monkeypatch: pytest.MonkeyPatch, chat_logs, workers, enabled, warned
):
    if workers is None:
        monkeypatch.delenv("WEB_CONCURRENCY", raising=False)
    else:
        monkeypatch.setenv("WEB_CONCURRENCY", workers)
    services = build_services(Settings(chat_enabled=enabled, chat_provider="disabled"))
    services.close()
    assert ("in-process counters allow up to 4 times CHAT_RATE_LIMIT" in chat_logs.text) is warned
