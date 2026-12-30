from __future__ import annotations

import json
import os
from dataclasses import dataclass
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from typing import Any, Literal, Protocol

from jsonschema import Draft202012Validator, SchemaError
from pydantic import BaseModel, Field, field_validator


class GenerateRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=16_000)
    max_output_tokens: int | None = Field(default=None, ge=1, le=32_768)
    response_schema: dict[str, Any] | None = None
    purpose: Literal["general", "voice"] = "general"

    @field_validator("response_schema")
    @classmethod
    def validate_response_schema(cls, schema: dict[str, Any] | None) -> dict[str, Any] | None:
        if schema is None:
            return None
        if len(json.dumps(schema, separators=(",", ":"))) > 16_384:
            raise ValueError("Response schema must be 16 KB or smaller.")

        def contains_reference(value: Any) -> bool:
            if isinstance(value, dict):
                return any(key in {"$ref", "$dynamicRef"} or contains_reference(item) for key, item in value.items())
            if isinstance(value, list):
                return any(contains_reference(item) for item in value)
            return False

        if contains_reference(schema):
            raise ValueError("Schema references are not supported.")
        try:
            Draft202012Validator.check_schema(schema)
        except SchemaError as exc:
            raise ValueError("Response schema is invalid JSON Schema.") from exc
        return schema


class TokenUsage(BaseModel):
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    total_tokens: int = Field(default=0, ge=0)


class GenerateResponse(BaseModel):
    request_id: str
    provider: str
    model: str
    text: str
    structured_data: Any | None = None
    usage: TokenUsage
    usage_estimated: bool = False
    created_at: str


class ModelProviderStatus(BaseModel):
    provider: str
    model: str
    role: Literal["primary", "fallback", "optional"]
    configured: bool
    enabled: bool


class ModelStatus(BaseModel):
    provider: str
    model: str
    configured: bool
    status: str
    max_output_tokens: int
    daily_token_limit: int
    tokens_today: int
    tokens_remaining_today: int
    fallback_enabled: bool
    providers: list[ModelProviderStatus]
    requests_today: int
    input_tokens_today: int
    output_tokens_today: int


@dataclass(frozen=True)
class ProviderResult:
    text: str
    usage: TokenUsage
    provider: str = "gemini"
    model: str = ""


class ModelProvider(Protocol):
    def generate(
        self,
        prompt: str,
        model: str,
        max_output_tokens: int,
        response_schema: dict[str, Any] | None = None,
    ) -> ProviderResult: ...


class ModelNotConfiguredError(Exception):
    pass


class ModelProviderError(Exception):
    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        retry_after: float | None = None,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.retry_after = retry_after
        self.retryable = retryable


def is_connection_failure(error: Exception) -> bool:
    retryable_names = {
        "APIConnectionError",
        "APITimeoutError",
        "ConnectError",
        "ConnectTimeout",
        "ReadTimeout",
        "TimeoutException",
    }
    return any(error_type.__name__ in retryable_names for error_type in type(error).__mro__)


class GeminiProvider:
    def __init__(self, api_key: str) -> None:
        self.api_key = api_key
        self._client = None

    def generate(
        self,
        prompt: str,
        model: str,
        max_output_tokens: int,
        response_schema: dict[str, Any] | None = None,
    ) -> ProviderResult:
        try:
            from google import genai

            if self._client is None:
                self._client = genai.Client(
                    api_key=self.api_key,
                    http_options=genai.types.HttpOptions(
                        timeout=30_000,
                        retry_options=genai.types.HttpRetryOptions(attempts=2),
                    ),
                )
            request = {
                "model": model,
                "input": prompt,
                "generation_config": {"max_output_tokens": max_output_tokens},
                "store": False,
            }
            if response_schema is not None:
                request["response_format"] = {
                    "type": "text",
                    "mime_type": "application/json",
                    "schema": response_schema,
                }
            interaction = self._client.interactions.create(**request)
            text = interaction.output_text
            if not isinstance(text, str) or not text.strip():
                raise ModelProviderError("Gemini returned no text output.")
            provider_usage = getattr(interaction, "usage", None)
            usage = TokenUsage(
                input_tokens=int(getattr(provider_usage, "total_input_tokens", 0) or 0),
                output_tokens=int(getattr(provider_usage, "total_output_tokens", 0) or 0),
                total_tokens=int(getattr(provider_usage, "total_tokens", 0) or 0),
            )
            return ProviderResult(text=text, usage=usage)
        except ModelProviderError:
            raise
        except Exception as exc:
            raise ModelProviderError(
                "Gemini request failed.", status_code=self._status_code(exc), retryable=self._is_retryable(exc)
            ) from exc

    def _status_code(self, exc: Exception) -> int | None:
        status_code = getattr(exc, "status_code", None)
        response = getattr(exc, "response", None)
        if status_code is None and response is not None:
            status_code = getattr(response, "status_code", None)
        try:
            return int(status_code) if status_code is not None else None
        except (TypeError, ValueError):
            return None

    def _is_retryable(self, exc: Exception) -> bool:
        status_code = self._status_code(exc)
        return (
            status_code in {408, 409, 429, 500, 502, 503, 504}
            or isinstance(exc, (TimeoutError, ConnectionError, OSError))
            or is_connection_failure(exc)
        )

    def generate_vision(
        self,
        prompt: str,
        image_bytes: bytes,
        mime_type: str,
        model: str,
        max_output_tokens: int,
        response_schema: dict[str, Any] | None = None,
    ) -> ProviderResult:
        return self.generate_multimodal(
            prompt=prompt,
            media_parts=[(image_bytes, mime_type)],
            model=model,
            max_output_tokens=max_output_tokens,
            response_schema=response_schema,
        )

    def generate_multimodal(
        self,
        prompt: str,
        media_parts: list[tuple[bytes, str]],
        model: str,
        max_output_tokens: int,
        response_schema: dict[str, Any] | None = None,
    ) -> ProviderResult:
        import base64

        try:
            from google import genai

            if self._client is None:
                self._client = genai.Client(
                    api_key=self.api_key,
                    http_options=genai.types.HttpOptions(
                        timeout=60_000,
                        retry_options=genai.types.HttpRetryOptions(attempts=2),
                    ),
                )
            content_items: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
            for raw_bytes, mime_type in media_parts[:16]:
                b64_data = base64.b64encode(raw_bytes).decode("ascii")
                content_items.append({"type": "image", "data": b64_data, "mime_type": mime_type})
            request: dict[str, Any] = {
                "model": model,
                "input": content_items,
                "generation_config": {"max_output_tokens": max_output_tokens},
                "store": False,
            }
            if response_schema is not None:
                request["response_format"] = {
                    "type": "text",
                    "mime_type": "application/json",
                    "schema": response_schema,
                }
            interaction = self._client.interactions.create(**request)
            text = interaction.output_text
            if not isinstance(text, str) or not text.strip():
                raise ModelProviderError("Gemini multimodal returned no text output.")
            provider_usage = getattr(interaction, "usage", None)
            usage = TokenUsage(
                input_tokens=int(getattr(provider_usage, "total_input_tokens", 0) or 0),
                output_tokens=int(getattr(provider_usage, "total_output_tokens", 0) or 0),
                total_tokens=int(getattr(provider_usage, "total_tokens", 0) or 0),
            )
            return ProviderResult(text=text, usage=usage)
        except ModelProviderError:
            raise
        except Exception as exc:
            raise ModelProviderError(
                "Gemini multimodal request failed.",
                status_code=self._status_code(exc),
                retryable=self._is_retryable(exc),
            ) from exc


class GroqProvider:
    endpoint = "https://api.groq.com/openai/v1/chat/completions"
    display_name = "Groq"

    def __init__(self, api_key: str, timeout_seconds: float = 45) -> None:
        self.api_key = api_key
        self.timeout_seconds = timeout_seconds

    def generate(
        self,
        prompt: str,
        model: str,
        max_output_tokens: int,
        response_schema: dict[str, Any] | None = None,
    ) -> ProviderResult:
        body: dict[str, Any] = {
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": max_output_tokens,
            "stream": False,
        }
        if response_schema is not None:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "mars_response", "strict": True, "schema": response_schema},
            }
        request = Request(
            self.endpoint,
            data=json.dumps(body).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
                "User-Agent": "mars-local-api/0.1",
            },
            method="POST",
        )
        try:
            with urlopen(request, timeout=self.timeout_seconds) as response:
                payload = json.load(response)
        except HTTPError as exc:
            retry_after = None
            try:
                retry_after_header = exc.headers.get("Retry-After") if exc.headers else None
                retry_after = float(retry_after_header) if retry_after_header else None
            except (TypeError, ValueError):
                pass
            retryable = exc.code in {408, 409, 429, 500, 502, 503, 504}
            raise ModelProviderError(
                f"{self.display_name} request failed.",
                status_code=exc.code,
                retry_after=retry_after,
                retryable=retryable,
            ) from exc
        except (TimeoutError, URLError, OSError) as exc:
            raise ModelProviderError(f"{self.display_name} request failed.", retryable=True) from exc

        try:
            text = payload["choices"][0]["message"]["content"]
            provider_usage = payload.get("usage", {})
            if not isinstance(text, str) or not text.strip():
                raise ValueError("No text was returned.")
            usage = TokenUsage(
                input_tokens=int(provider_usage.get("prompt_tokens", 0) or 0),
                output_tokens=int(provider_usage.get("completion_tokens", 0) or 0),
                total_tokens=int(provider_usage.get("total_tokens", 0) or 0),
            )
            return ProviderResult(text=text, usage=usage)
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise ModelProviderError(f"{self.display_name} returned an invalid response.") from exc


class NvidiaProvider(GroqProvider):
    endpoint = "https://integrate.api.nvidia.com/v1/chat/completions"
    display_name = "NVIDIA NIM"


class ModelGateway:
    def __init__(
        self,
        api_key: str | None,
        model: str = "gemini-3.5-flash-lite",
        max_output_tokens: int = 1024,
        provider: ModelProvider | None = None,
        fallback_provider: ModelProvider | None = None,
        fallback_model: str | None = None,
        fallback_enabled: bool = False,
        daily_token_limit: int = 100_000,
        primary_provider_name: Literal["gemini", "nvidia"] = "gemini",
        gemini_configured: bool | None = None,
        nvidia_configured: bool | None = None,
        gemini_model: str = "gemini-3.5-flash-lite",
        nvidia_model: str = "nvidia/nemotron-3.5-lightning-30b-a3b",
        gemini_provider: ModelProvider | None = None,
    ) -> None:
        self.model = model
        self.max_output_tokens = max(1, min(max_output_tokens, 32_768))
        self.daily_token_limit = max(1, min(daily_token_limit, 10_000_000))
        self.primary_provider_name = primary_provider_name
        self.gemini_model = model if primary_provider_name == "gemini" else gemini_model
        self.nvidia_model = model if primary_provider_name == "nvidia" else nvidia_model
        self.provider: ModelProvider | None = provider
        self.fallback_provider = fallback_provider
        self.fallback_model = fallback_model or ""
        self.fallback_enabled = fallback_enabled
        if self.provider is None and api_key:
            self.provider = (
                NvidiaProvider(api_key)
                if self.primary_provider_name == "nvidia"
                else GeminiProvider(api_key)
            )
        self.gemini_provider = (
            self.provider
            if self.primary_provider_name == "gemini"
            else gemini_provider
        )
        self.gemini_configured = (
            self.provider is not None and self.primary_provider_name == "gemini"
            if gemini_configured is None
            else gemini_configured
        )
        self.nvidia_configured = (
            self.provider is not None and self.primary_provider_name == "nvidia"
            if nvidia_configured is None
            else nvidia_configured
        )

    @classmethod
    def from_env(cls) -> ModelGateway:
        try:
            max_output_tokens = int(os.getenv("MARS_MAX_OUTPUT_TOKENS", "1024"))
        except ValueError:
            max_output_tokens = 1024
        try:
            daily_token_limit = int(os.getenv("MARS_DAILY_TOKEN_LIMIT", "100000"))
        except ValueError:
            daily_token_limit = 100_000
        fallback_enabled = os.getenv("MARS_ENABLE_PROVIDER_FALLBACK", "false").lower() in {
            "1", "true", "yes", "on"
        }
        fallback_key = os.getenv("GROQ_API_KEY", "").strip()
        fallback_model = os.getenv("MARS_GROQ_MODEL", "").strip()
        primary_provider_name = os.getenv("MARS_PRIMARY_PROVIDER", "gemini").strip().lower()
        if primary_provider_name not in {"gemini", "nvidia"}:
            primary_provider_name = "gemini"
        gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
        nvidia_key = os.getenv("NVIDIA_API_KEY", "").strip()
        gemini_model = os.getenv("MARS_GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"
        nvidia_model = os.getenv("MARS_NVIDIA_MODEL", "nvidia/nemotron-3.5-lightning-30b-a3b").strip() or "nvidia/nemotron-3.5-lightning-30b-a3b"
        model = nvidia_model if primary_provider_name == "nvidia" else gemini_model
        return cls(
            api_key=(nvidia_key if primary_provider_name == "nvidia" else gemini_key) or None,
            model=model,
            max_output_tokens=max_output_tokens,
            fallback_provider=GroqProvider(fallback_key) if fallback_key and fallback_model else None,
            fallback_model=fallback_model,
            fallback_enabled=fallback_enabled,
            daily_token_limit=daily_token_limit,
            primary_provider_name=primary_provider_name,
            gemini_configured=bool(gemini_key),
            nvidia_configured=bool(nvidia_key),
            gemini_model=gemini_model,
            nvidia_model=nvidia_model,
            gemini_provider=(
                GeminiProvider(gemini_key)
                if primary_provider_name == "nvidia" and gemini_key
                else None
            ),
        )

    @property
    def configured(self) -> bool:
        return self.provider is not None or (self.fallback_enabled and self.fallback_provider is not None)

    @property
    def voice_configured(self) -> bool:
        return self.gemini_provider is not None or (
            self.fallback_enabled and self.fallback_provider is not None
        )

    @property
    def active_provider(self) -> str:
        if self.provider is not None:
            return self.primary_provider_name
        if self.fallback_enabled and self.fallback_provider is not None:
            return "groq"
        return self.primary_provider_name

    @property
    def active_model(self) -> str:
        if self.provider is not None:
            return self.model
        if self.fallback_enabled and self.fallback_provider is not None:
            return self.fallback_model
        return self.model

    def output_token_limit(self, requested_max_output_tokens: int | None = None) -> int:
        if requested_max_output_tokens is None:
            return self.max_output_tokens
        return min(self.max_output_tokens, requested_max_output_tokens)

    def providers_status(self) -> list[ModelProviderStatus]:
        return [
            ModelProviderStatus(
                provider="gemini",
                model=self.gemini_model,
                role="primary" if self.primary_provider_name == "gemini" else "optional",
                configured=self.gemini_configured,
                enabled=self.provider is not None and self.primary_provider_name == "gemini",
            ),
            ModelProviderStatus(
                provider="groq",
                model=self.fallback_model or "not configured",
                role="fallback",
                configured=self.fallback_provider is not None,
                enabled=self.fallback_enabled,
            ),
            ModelProviderStatus(
                provider="nvidia",
                model=self.nvidia_model,
                role="primary" if self.primary_provider_name == "nvidia" else "optional",
                configured=self.nvidia_configured,
                enabled=self.provider is not None and self.primary_provider_name == "nvidia",
            ),
        ]

    def generate(
        self,
        prompt: str,
        requested_max_output_tokens: int | None = None,
        response_schema: dict[str, Any] | None = None,
    ) -> ProviderResult:
        if self.provider is None:
            if self.fallback_enabled and self.fallback_provider is not None:
                return self._generate_with(
                    self.fallback_provider,
                    "groq",
                    self.fallback_model,
                    prompt,
                    requested_max_output_tokens,
                    response_schema,
                )
            raise ModelNotConfiguredError("No enabled model provider is configured.")
        max_output_tokens = self.output_token_limit(requested_max_output_tokens)
        try:
            result = self.provider.generate(prompt, self.model, max_output_tokens, response_schema)
            return ProviderResult(result.text, result.usage, self.primary_provider_name, self.model)
        except ModelProviderError as exc:
            if not (self.fallback_enabled and self.fallback_provider is not None and exc.retryable):
                raise
            return self._generate_with(
                self.fallback_provider,
                "groq",
                self.fallback_model,
                prompt,
                requested_max_output_tokens,
                response_schema,
            )
        except Exception as exc:
            raise ModelProviderError("Model provider request failed.") from exc

    def generate_vision(
        self,
        prompt: str,
        image_bytes: bytes,
        mime_type: str = "image/png",
        requested_max_output_tokens: int | None = None,
        response_schema: dict[str, Any] | None = None,
    ) -> ProviderResult:
        """Analyze a single image using Gemini multimodal vision."""
        return self.generate_multimodal(
            prompt=prompt,
            media_parts=[(image_bytes, mime_type)],
            requested_max_output_tokens=requested_max_output_tokens,
            response_schema=response_schema,
        )

    def generate_multimodal(
        self,
        prompt: str,
        media_parts: list[tuple[bytes, str]],
        requested_max_output_tokens: int | None = None,
        response_schema: dict[str, Any] | None = None,
    ) -> ProviderResult:
        """Analyze multiple images/keyframes with Gemini multimodal vision."""
        provider = self.gemini_provider
        if provider is None or not hasattr(provider, "generate_multimodal"):
            raise ModelNotConfiguredError("Gemini multimodal vision is not configured. Set GEMINI_API_KEY in .env.")
        max_output_tokens = self.output_token_limit(requested_max_output_tokens)
        result = provider.generate_multimodal(
            prompt=prompt,
            media_parts=media_parts,
            model=self.gemini_model,
            max_output_tokens=max_output_tokens,
            response_schema=response_schema,
        )
        return ProviderResult(result.text, result.usage, "gemini", self.gemini_model)

    def generate_voice(
        self,
        prompt: str,
        requested_max_output_tokens: int | None = None,
        response_schema: dict[str, Any] | None = None,
    ) -> ProviderResult:
        """Generate an explicit Voice Centre response using only Gemini or Groq."""
        if self.gemini_provider is None:
            if self.fallback_enabled and self.fallback_provider is not None:
                return self._generate_with(
                    self.fallback_provider,
                    "groq",
                    self.fallback_model,
                    prompt,
                    requested_max_output_tokens,
                    response_schema,
                )
            raise ModelNotConfiguredError("No approved Voice Centre provider is enabled.")

        try:
            return self._generate_with(
                self.gemini_provider,
                "gemini",
                self.gemini_model,
                prompt,
                requested_max_output_tokens,
                response_schema,
            )
        except ModelProviderError as exc:
            if not (self.fallback_enabled and self.fallback_provider is not None and exc.retryable):
                raise
            return self._generate_with(
                self.fallback_provider,
                "groq",
                self.fallback_model,
                prompt,
                requested_max_output_tokens,
                response_schema,
            )

    def _generate_with(
        self,
        provider: ModelProvider,
        provider_name: str,
        model: str,
        prompt: str,
        requested_max_output_tokens: int | None,
        response_schema: dict[str, Any] | None,
    ) -> ProviderResult:
        max_output_tokens = self.output_token_limit(requested_max_output_tokens)
        try:
            result = provider.generate(prompt, model, max_output_tokens, response_schema)
            return ProviderResult(result.text, result.usage, provider_name, model)
        except ModelProviderError:
            raise
        except Exception as exc:
            raise ModelProviderError("Model provider request failed.") from exc
