"""Tests for the OpenAI-compatible model client."""

from __future__ import annotations

import httpx
import pytest

from agentforge.model_client import (
    ModelAuthenticationError,
    ModelClient,
    ModelConfig,
    ModelConfigurationError,
    ModelConnectionError,
    ModelProviderError,
    ModelResponseError,
    ModelTimeoutError,
)


@pytest.fixture
def config() -> ModelConfig:
    return ModelConfig(base_url="https://example.test/v1", model="test-model")


def make_client(handler, config: ModelConfig) -> ModelClient:
    transport = httpx.MockTransport(handler)
    return ModelClient(config, http_client=httpx.Client(transport=transport))


def test_successful_completion_sends_expected_request(monkeypatch, config):
    monkeypatch.setenv("AGENTFORGE_API_KEY", "test-secret")

    def handler(request):
        assert request.method == "POST"
        assert str(request.url) == "https://example.test/v1/chat/completions"
        assert request.headers["Authorization"] == "Bearer test-secret"
        assert request.read()
        assert request.headers["Content-Type"] == "application/json"
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "Hello from the fake model"}}]},
        )

    client = make_client(handler, config)
    assert client.complete([{"role": "user", "content": "Hello"}]) == ("Hello from the fake model")
    client.close()


def test_trailing_slash_is_normalized(monkeypatch, config):
    monkeypatch.setenv("AGENTFORGE_API_KEY", "test-secret")
    config = ModelConfig(base_url="https://example.test/v1/", model="test-model")
    client = make_client(
        lambda request: httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]}),
        config,
    )
    assert client.complete([{"role": "user", "content": "Hi"}]) == "ok"
    client.close()


def test_missing_api_key_fails_before_request(monkeypatch, config):
    monkeypatch.delenv("AGENTFORGE_API_KEY", raising=False)
    client = make_client(lambda request: pytest.fail("request should not be sent"), config)
    with pytest.raises(ModelConfigurationError, match="AGENTFORGE_API_KEY"):
        client.complete([{"role": "user", "content": "Hi"}])
    client.close()


@pytest.mark.parametrize(
    "kwargs",
    [
        {"base_url": "not-a-url", "model": "m"},
        {"base_url": "ftp://example.test/v1", "model": "m"},
        {"base_url": "https://user:pass@example.test/v1", "model": "m"},
        {"base_url": "https://example.test/v1?token=x", "model": "m"},
        {"base_url": "https://example.test/v1", "model": " "},
        {"base_url": "https://example.test/v1", "model": "m", "timeout_seconds": 0},
        {"base_url": "https://example.test/v1", "model": "m", "timeout_seconds": float("inf")},
    ],
)
def test_invalid_configuration(kwargs):
    with pytest.raises(ModelConfigurationError):
        ModelConfig(**kwargs)


@pytest.mark.parametrize(
    "messages",
    [
        [],
        "not messages",
        [{"role": "unknown", "content": "Hi"}],
        [{"role": "user", "content": None}],
        ["not a mapping"],
    ],
)
def test_invalid_messages_fail_before_request(monkeypatch, config, messages):
    monkeypatch.setenv("AGENTFORGE_API_KEY", "test-secret")
    client = make_client(lambda request: pytest.fail("request should not be sent"), config)
    with pytest.raises(ModelConfigurationError):
        client.complete(messages)
    client.close()


@pytest.mark.parametrize("status", [401, 403])
def test_authentication_errors(monkeypatch, config, status):
    monkeypatch.setenv("AGENTFORGE_API_KEY", "test-secret")
    client = make_client(lambda request: httpx.Response(status), config)
    with pytest.raises(ModelAuthenticationError, match=f"HTTP {status}"):
        client.complete([{"role": "user", "content": "Hi"}])
    client.close()


@pytest.mark.parametrize("status", [400, 404, 429, 500, 503])
def test_provider_status_errors(monkeypatch, config, status):
    monkeypatch.setenv("AGENTFORGE_API_KEY", "test-secret")
    client = make_client(lambda request: httpx.Response(status), config)
    with pytest.raises(ModelProviderError, match=f"HTTP {status}"):
        client.complete([{"role": "user", "content": "Hi"}])
    client.close()


def test_timeout_error_is_normalized(monkeypatch, config):
    monkeypatch.setenv("AGENTFORGE_API_KEY", "test-secret")

    def handler(request):
        raise httpx.ReadTimeout("private transport detail")

    client = make_client(handler, config)
    with pytest.raises(ModelTimeoutError, match="timed out"):
        client.complete([{"role": "user", "content": "Hi"}])
    client.close()


def test_connection_error_is_normalized(monkeypatch, config):
    monkeypatch.setenv("AGENTFORGE_API_KEY", "test-secret")

    def handler(request):
        raise httpx.ConnectError("private transport detail")

    client = make_client(handler, config)
    with pytest.raises(ModelConnectionError, match="Could not connect"):
        client.complete([{"role": "user", "content": "Hi"}])
    client.close()


@pytest.mark.parametrize(
    "body",
    [
        "not json",
        {},
        {"choices": []},
        {"choices": [{"message": {}}]},
        {"choices": [{"message": {"content": None}}]},
    ],
)
def test_malformed_responses_raise_clear_error(monkeypatch, config, body):
    monkeypatch.setenv("AGENTFORGE_API_KEY", "test-secret")
    client = make_client(lambda request: httpx.Response(200, json=body), config)
    with pytest.raises(ModelResponseError):
        client.complete([{"role": "user", "content": "Hi"}])
    client.close()


def test_invalid_json_response_raises_clear_error(monkeypatch, config):
    monkeypatch.setenv("AGENTFORGE_API_KEY", "test-secret")
    client = make_client(lambda request: httpx.Response(200, content=b"not json"), config)
    with pytest.raises(ModelResponseError):
        client.complete([{"role": "user", "content": "Hi"}])
    client.close()



def test_transient_provider_error_retries_then_succeeds(monkeypatch, config):
    monkeypatch.setenv("AGENTFORGE_API_KEY", "test-secret")
    attempts = 0

    def handler(request):
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            return httpx.Response(503)
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "recovered"}}]},
        )

    retry_config = ModelConfig(
        base_url=config.base_url,
        model=config.model,
        retry_attempts=2,
        retry_backoff_seconds=0,
    )
    client = make_client(handler, retry_config)
    assert client.complete([{"role": "user", "content": "Hi"}]) == "recovered"
    assert attempts == 3
    client.close()


def test_retry_exhaustion_returns_provider_error(monkeypatch, config):
    monkeypatch.setenv("AGENTFORGE_API_KEY", "test-secret")
    attempts = 0

    def handler(request):
        nonlocal attempts
        attempts += 1
        return httpx.Response(503)

    retry_config = ModelConfig(
        base_url=config.base_url,
        model=config.model,
        retry_attempts=2,
        retry_backoff_seconds=0,
    )
    client = make_client(handler, retry_config)
    with pytest.raises(ModelProviderError, match="HTTP 503"):
        client.complete([{"role": "user", "content": "Hi"}])
    assert attempts == 3
    client.close()


def test_authentication_failure_is_not_retried(monkeypatch, config):
    monkeypatch.setenv("AGENTFORGE_API_KEY", "test-secret")
    attempts = 0

    def handler(request):
        nonlocal attempts
        attempts += 1
        return httpx.Response(401)

    retry_config = ModelConfig(
        base_url=config.base_url,
        model=config.model,
        retry_attempts=4,
        retry_backoff_seconds=0,
    )
    client = make_client(handler, retry_config)
    with pytest.raises(ModelAuthenticationError):
        client.complete([{"role": "user", "content": "Hi"}])
    assert attempts == 1
    client.close()


@pytest.mark.parametrize(
    "kwargs",
    [
        {"retry_attempts": -1},
        {"retry_attempts": 6},
        {"retry_attempts": True},
        {"retry_backoff_seconds": -0.1},
        {"retry_backoff_seconds": 10.1},
        {"retry_backoff_seconds": float("nan")},
    ],
)
def test_invalid_retry_configuration(kwargs):
    with pytest.raises(ModelConfigurationError):
        ModelConfig(base_url="https://example.test/v1", model="test-model", **kwargs)
