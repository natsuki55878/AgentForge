"""Provider-independent client for OpenAI-compatible chat completion APIs."""

from __future__ import annotations

import math
import os
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx


class ModelClientError(RuntimeError):
    """Base class for model client failures."""


class ModelConfigurationError(ModelClientError, ValueError):
    """Raised when model client configuration or input is invalid."""


class ModelAuthenticationError(ModelClientError):
    """Raised when the provider rejects the API key."""


class ModelConnectionError(ModelClientError):
    """Raised when the provider cannot be reached."""


class ModelTimeoutError(ModelClientError):
    """Raised when a provider request times out."""


class ModelProviderError(ModelClientError):
    """Raised when the provider returns an unsuccessful HTTP status."""

    def __init__(self, status_code: int) -> None:
        self.status_code = status_code
        super().__init__(f"The model provider returned HTTP {status_code}")


class ModelResponseError(ModelClientError):
    """Raised when the provider response is not a valid chat completion."""


@dataclass(frozen=True, slots=True)
class ModelConfig:
    """Connection settings for an OpenAI-compatible chat endpoint.

    `base_url` is the API root, usually ending in `/v1`, not the
    `/chat/completions` endpoint itself. The API key is read from the
    environment variable named by `api_key_env`.
    """

    base_url: str
    model: str
    api_key_env: str = "AGENTFORGE_API_KEY"
    timeout_seconds: float = 30.0
    retry_attempts: int = 2
    retry_backoff_seconds: float = 0.5

    def __post_init__(self) -> None:
        if not isinstance(self.base_url, str):
            raise ModelConfigurationError("base_url must be a string")
        parsed = urlsplit(self.base_url)
        if (
            not self.base_url.strip()
            or parsed.scheme not in {"http", "https"}
            or not parsed.netloc
            or parsed.query
            or parsed.fragment
        ):
            raise ModelConfigurationError(
                "base_url must be an absolute HTTP(S) API root without query or fragment"
            )
        if parsed.username or parsed.password:
            raise ModelConfigurationError("base_url must not contain embedded credentials")
        if not isinstance(self.model, str) or not self.model.strip():
            raise ModelConfigurationError("model must be a non-empty string")
        if not isinstance(self.api_key_env, str) or not self.api_key_env.strip():
            raise ModelConfigurationError("api_key_env must be a non-empty string")
        if (
            isinstance(self.timeout_seconds, bool)
            or not isinstance(self.timeout_seconds, (int, float))
            or not math.isfinite(self.timeout_seconds)
            or self.timeout_seconds <= 0
        ):
            raise ModelConfigurationError("timeout_seconds must be a positive finite number")
        if (
            isinstance(self.retry_attempts, bool)
            or not isinstance(self.retry_attempts, int)
            or not 0 <= self.retry_attempts <= 5
        ):
            raise ModelConfigurationError("retry_attempts must be an integer from 0 to 5")
        if (
            isinstance(self.retry_backoff_seconds, bool)
            or not isinstance(self.retry_backoff_seconds, (int, float))
            or not math.isfinite(self.retry_backoff_seconds)
            or not 0 <= self.retry_backoff_seconds <= 10
        ):
            raise ModelConfigurationError(
                "retry_backoff_seconds must be a finite number from 0 to 10"
            )


class ModelClient:
    """Small synchronous client for OpenAI-compatible chat completions."""

    def __init__(
        self,
        config: ModelConfig,
        *,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.config = config
        self._owns_client = http_client is None
        self._http = http_client or httpx.Client(timeout=config.timeout_seconds)

    def complete(self, messages: Sequence[Mapping[str, str]]) -> str:
        """Send text messages and return the assistant's text response."""
        payload_messages = self._validate_messages(messages)
        api_key = os.environ.get(self.config.api_key_env, "").strip()
        if not api_key:
            raise ModelConfigurationError(
                f"API key environment variable {self.config.api_key_env!r} is not set"
            )

        url = f"{self.config.base_url.rstrip('/')}/chat/completions"
        retryable_statuses = {408, 409, 425, 429}
        for attempt in range(self.config.retry_attempts + 1):
            try:
                response = self._http.post(
                    url,
                    headers={
                        "Authorization": f"Bearer {api_key}",
                        "Content-Type": "application/json",
                    },
                    json={"model": self.config.model, "messages": payload_messages},
                )
            except httpx.TimeoutException as exc:
                if attempt >= self.config.retry_attempts:
                    raise ModelTimeoutError("The model request timed out") from exc
            except httpx.HTTPError as exc:
                if attempt >= self.config.retry_attempts:
                    raise ModelConnectionError("Could not connect to the model provider") from exc
            else:
                if response.status_code in {401, 403}:
                    raise ModelAuthenticationError(
                        f"The model provider rejected the API key (HTTP {response.status_code})"
                    )
                if not response.is_success:
                    error = ModelProviderError(response.status_code)
                    retryable = (
                        response.status_code in retryable_statuses
                        or response.status_code >= 500
                    )
                    if not retryable or attempt >= self.config.retry_attempts:
                        raise error
                else:
                    break
            time.sleep(self.config.retry_backoff_seconds * (2**attempt))
        else:
            raise ModelConnectionError("The model request exhausted its retry attempts")

        try:
            data = response.json()
            content = data["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise ModelResponseError(
                "The model provider returned an invalid chat completion response"
            ) from exc

        if not isinstance(content, str):
            raise ModelResponseError("The model provider response did not contain assistant text")
        return content

    @staticmethod
    def _validate_messages(
        messages: Sequence[Mapping[str, str]],
    ) -> list[dict[str, str]]:
        if isinstance(messages, (str, bytes)) or not messages:
            raise ModelConfigurationError("messages must be a non-empty sequence")

        validated: list[dict[str, str]] = []
        allowed_roles = {"system", "developer", "user", "assistant", "tool"}
        for index, message in enumerate(messages):
            if not isinstance(message, Mapping):
                raise ModelConfigurationError(f"message {index} must be a mapping")
            role = message.get("role")
            content = message.get("content")
            if not isinstance(role, str) or role not in allowed_roles:
                raise ModelConfigurationError(f"message {index} has an unsupported role")
            if not isinstance(content, str):
                raise ModelConfigurationError(f"message {index} content must be text")
            validated.append({"role": role, "content": content})
        return validated

    def close(self) -> None:
        """Close the HTTP session if this client created it."""
        if self._owns_client:
            self._http.close()

    def __enter__(self) -> ModelClient:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
