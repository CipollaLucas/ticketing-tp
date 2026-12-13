"""EmbeddingPort adapters, exercised only through httpx.MockTransport (no network)."""

import json

import httpx
import pytest

from recommendations_service.adapters.embedding import (
    DisabledEmbedding,
    OpenAICompatibleEmbedding,
    build_embedding_port,
)
from recommendations_service.domain.embedding import (
    DOCUMENT,
    QUERY,
    EmbeddingPort,
    apply_prompt,
    document_text,
)

DIMS = 4
MODEL = "embeddinggemma:300m"


def _ok_body(count: int, dims: int = DIMS) -> dict:
    return {
        "data": [{"index": i, "embedding": [float(i)] * dims} for i in range(count)],
        "model": MODEL,
    }


def _adapter(handler, *, api_key: str = "", dims: int = DIMS) -> OpenAICompatibleEmbedding:
    return OpenAICompatibleEmbedding(
        base_url="http://ollama.test/v1",
        model=MODEL,
        dimensions=dims,
        api_key=api_key,
        timeout_seconds=3.0,
        transport=httpx.MockTransport(handler),
    )


class Recorder:
    def __init__(self, respond=None):
        self.requests: list[httpx.Request] = []
        self._respond = respond or (
            lambda request: httpx.Response(
                200, json=_ok_body(len(json.loads(request.content)["input"]))
            )
        )

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self._respond(request)

    def bodies(self) -> list[dict]:
        return [json.loads(r.content) for r in self.requests]


def test_adapters_satisfy_the_port():
    assert isinstance(_adapter(Recorder()), EmbeddingPort)
    assert isinstance(DisabledEmbedding(), EmbeddingPort)


def test_success_returns_vectors_in_input_order():
    def respond(request):
        # The provider may answer out of order; `index` decides.
        return httpx.Response(
            200,
            json={
                "data": [
                    {"index": 1, "embedding": [1.0] * DIMS},
                    {"index": 0, "embedding": [0.0] * DIMS},
                ]
            },
        )

    result = _adapter(Recorder(respond)).embed(["a", "b"], QUERY)
    assert result.available is True
    assert result.vectors == ([0.0] * DIMS, [1.0] * DIMS)


def test_request_goes_to_embeddings_with_only_the_texts_and_the_model():
    recorder = Recorder()
    _adapter(recorder).embed(["festival de jazz"], QUERY)

    (request,) = recorder.requests
    assert request.method == "POST"
    assert str(request.url) == "http://ollama.test/v1/embeddings"
    (body,) = recorder.bodies()
    assert set(body) == {"model", "input"}
    assert body["model"] == MODEL
    assert body["input"] == ["task: search result | query: festival de jazz"]


def test_body_holds_no_identity_or_token_even_with_an_api_key():
    recorder = Recorder()
    _adapter(recorder, api_key="sk-secret").embed(["rock"], QUERY)

    raw = recorder.requests[0].content.decode()
    assert "sk-secret" not in raw
    assert set(json.loads(raw)) == {"model", "input"}
    assert recorder.requests[0].headers["authorization"] == "Bearer sk-secret"


def test_no_authorization_header_without_an_api_key():
    recorder = Recorder()
    _adapter(recorder).embed(["rock"], QUERY)
    assert "authorization" not in recorder.requests[0].headers


def test_trailing_slash_in_base_url_is_tolerated():
    recorder = Recorder()
    adapter = OpenAICompatibleEmbedding(
        base_url="http://ollama.test/v1/",
        model=MODEL,
        dimensions=DIMS,
        transport=httpx.MockTransport(recorder),
    )
    assert adapter.embed(["x"], QUERY).available
    assert str(recorder.requests[0].url) == "http://ollama.test/v1/embeddings"


def test_document_prompt_is_applied():
    recorder = Recorder()
    text = document_text("Noche de Jazz", "Teatro Colón", "Música en vivo")
    _adapter(recorder).embed([text], DOCUMENT)
    assert recorder.bodies()[0]["input"] == [
        "title: Noche de Jazz | text: Teatro Colón. Música en vivo"
    ]


def test_prompt_helpers_match_embeddinggemma_task_prompts():
    assert document_text("N", "V", "D") == "N | text: V. D"
    assert apply_prompt(DOCUMENT, "N | text: V. D") == "title: N | text: V. D"
    assert apply_prompt(QUERY, "rock") == "task: search result | query: rock"


def test_batches_of_at_most_64_texts():
    recorder = Recorder()
    texts = [f"t{i}" for i in range(130)]
    result = _adapter(recorder).embed(texts, DOCUMENT)

    assert [len(b["input"]) for b in recorder.bodies()] == [64, 64, 2]
    assert result.available is True
    assert len(result.vectors) == 130


def test_empty_input_makes_no_request():
    recorder = Recorder()
    result = _adapter(recorder).embed([], QUERY)
    assert result.available is True
    assert result.vectors == ()
    assert recorder.requests == []


def test_timeout_is_three_seconds_by_default():
    seen: dict = {}

    def respond(request):
        seen.update(request.extensions["timeout"])
        return httpx.Response(200, json=_ok_body(1))

    adapter = OpenAICompatibleEmbedding(
        base_url="http://ollama.test/v1",
        model=MODEL,
        dimensions=DIMS,
        transport=httpx.MockTransport(respond),
    )
    assert adapter.embed(["x"], QUERY).available
    assert seen == {"connect": 3.0, "read": 3.0, "write": 3.0, "pool": 3.0}


@pytest.mark.parametrize(
    "error",
    [httpx.ReadTimeout("slow"), httpx.ConnectTimeout("slow"), httpx.ConnectError("down")],
)
def test_timeout_or_transport_error_is_unavailable_not_raised(error):
    def respond(request):
        raise error

    result = _adapter(Recorder(respond)).embed(["x"], QUERY)
    assert result.available is False
    assert result.vectors == ()
    assert result.reason in {"timeout", "transport_error"}


@pytest.mark.parametrize("status", [400, 401, 404, 429, 500, 503])
def test_non_200_is_unavailable(status):
    result = _adapter(Recorder(lambda r: httpx.Response(status, text="boom"))).embed(["x"], QUERY)
    assert result.available is False
    assert result.reason == "http_status"


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, text="not json"),
        httpx.Response(200, json=["list"]),
        httpx.Response(200, json={}),
        httpx.Response(200, json={"data": "nope"}),
        httpx.Response(200, json={"data": [{"index": 0}]}),
        httpx.Response(200, json={"data": [{"index": 0, "embedding": "abc"}]}),
        httpx.Response(200, json={"data": [{"index": 0, "embedding": [1.0, "x", 2.0, 3.0]}]}),
        httpx.Response(200, json={"data": [{"index": 0, "embedding": [True] * DIMS}]}),
        httpx.Response(200, json={"data": [{"index": 5, "embedding": [1.0] * DIMS}]}),
    ],
)
def test_malformed_body_is_unavailable(response):
    result = _adapter(Recorder(lambda r: response)).embed(["x"], QUERY)
    assert result.available is False
    assert result.reason == "malformed_response"


def test_wrong_vector_length_is_unavailable():
    result = _adapter(Recorder(lambda r: httpx.Response(200, json=_ok_body(1, dims=3)))).embed(
        ["x"], QUERY
    )
    assert result.available is False
    assert result.reason == "malformed_response"


def test_wrong_vector_count_is_unavailable():
    result = _adapter(Recorder(lambda r: httpx.Response(200, json=_ok_body(1)))).embed(
        ["a", "b"], QUERY
    )
    assert result.available is False
    assert result.reason == "malformed_response"


def test_failure_in_a_later_batch_makes_the_whole_call_unavailable():
    calls = {"n": 0}

    def respond(request):
        calls["n"] += 1
        if calls["n"] == 2:
            return httpx.Response(500)
        return httpx.Response(200, json=_ok_body(len(json.loads(request.content)["input"])))

    result = _adapter(Recorder(respond)).embed([f"t{i}" for i in range(70)], DOCUMENT)
    assert result.available is False
    assert result.vectors == ()


def test_disabled_adapter_is_always_unavailable_and_makes_no_call():
    adapter = DisabledEmbedding()
    for kind in (DOCUMENT, QUERY):
        result = adapter.embed(["x"], kind)
        assert result.available is False
        assert result.vectors == ()
        assert result.reason == "disabled"
    assert adapter.embed([], QUERY).available is False


def test_factory_selects_the_adapter_from_the_provider_setting():
    from recommendations_service.settings import Settings

    assert isinstance(
        build_embedding_port(Settings(embedding_provider="disabled")), DisabledEmbedding
    )
    port = build_embedding_port(Settings(embedding_provider="openai-compatible"))
    assert isinstance(port, OpenAICompatibleEmbedding)


def test_factory_rejects_an_unknown_provider():
    from recommendations_service.settings import Settings

    with pytest.raises(ValueError):
        build_embedding_port(Settings(embedding_provider="mystery"))


def test_settings_defaults_follow_design_d5():
    from recommendations_service.settings import Settings

    s = Settings()
    assert s.embedding_provider == "disabled"
    assert s.embedding_base_url == "http://h5-ollama:11434/v1"
    assert s.embedding_model == "embeddinggemma:300m"
    assert s.embedding_dimensions == 768
    assert s.embedding_api_key == ""
    assert s.embedding_timeout_seconds == 3.0


@pytest.mark.parametrize(
    "raw_body",
    [
        '{"data": [{"index": 0, "embedding": [NaN, 1.0, 2.0, 3.0]}]}',
        '{"data": [{"index": 0, "embedding": [Infinity, 1.0, 2.0, 3.0]}]}',
        '{"data": [{"index": 0, "embedding": [-Infinity, 1.0, 2.0, 3.0]}]}',
        '{"data": [{"index": 0, "embedding": [1e400, 1.0, 2.0, 3.0]}]}',
    ],
)
def test_non_finite_vector_entries_are_a_malformed_response(raw_body: str):
    response = httpx.Response(
        200, content=raw_body.encode(), headers={"content-type": "application/json"}
    )
    result = _adapter(Recorder(lambda r: response)).embed(["x"], QUERY)
    assert result.available is False
    assert result.reason == "malformed_response"
    assert result.vectors == ()


def test_a_non_ascii_api_key_is_a_transport_error_not_an_exception(caplog):
    recorder = Recorder()
    with caplog.at_level("DEBUG"):
        result = _adapter(recorder, api_key="clave-secreta-ñ").embed(["x"], QUERY)
    assert result.available is False
    assert result.reason == "transport_error"
    assert recorder.requests == []
    assert "clave-secreta" not in caplog.text


def test_text_that_cannot_be_encoded_is_a_transport_error_not_an_exception():
    recorder = Recorder()
    result = _adapter(recorder).embed(["lone surrogate \ud800"], QUERY)
    assert (result.available, result.reason) == (False, "transport_error")
    assert recorder.requests == []


def test_callers_pass_raw_text_because_the_adapter_adds_the_task_prompt():
    """The prompt is added here, once: a caller that pre-prefixed would send it twice.

    So callers (the use case and the reindex) pass the raw `document_text(...)` or the raw
    preference text, and the content hash of a vector is computed over that raw text.
    """
    recorder = Recorder()
    raw = document_text("Noche de Jazz", "Teatro Colón", "Música en vivo")
    _adapter(recorder).embed([raw, apply_prompt(DOCUMENT, raw)], DOCUMENT)
    sent = recorder.bodies()[0]["input"]
    assert sent[0] == apply_prompt(DOCUMENT, raw)
    assert sent[1] == "title: title: " + raw
    assert OpenAICompatibleEmbedding.embed.__doc__ is not None
    assert "raw" in OpenAICompatibleEmbedding.embed.__doc__
