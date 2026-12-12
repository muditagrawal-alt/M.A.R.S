from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Any, Protocol

from jsonschema import Draft202012Validator, SchemaError
from pydantic import BaseModel, Field, field_validator


class GenerateRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=16_000)
    max_output_tokens: int | None = Field(default=None, ge=1, le=32_768)
    response_schema: dict[str, Any] | None = None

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
    created_at: str


class ModelStatus(BaseModel):
    provider: str
    model: str
    configured: bool
    status: str
    max_output_tokens: int
    requests_today: int
    input_tokens_today: int
    output_tokens_today: int


@dataclass(frozen=True)
class ProviderResult:
    text: str
    usage: TokenUsage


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
    pass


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
                self._client = genai.Client(api_key=self.api_key)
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
            raise ModelProviderError("Gemini request failed.") from exc


class ModelGateway:
    def __init__(
        self,
        api_key: str | None,
        model: str = "gemini-3.8-flash",
        max_output_tokens: int = 1024,
        provider: ModelProvider | None = None,
    ) -> None:
        self.model = model
        self.max_output_tokens = max(1, min(max_output_tokens, 32_768))
        self.provider: ModelProvider | None = provider
        if self.provider is None and api_key:
            self.provider = GeminiProvider(api_key)

    @classmethod
    def from_env(cls) -> ModelGateway:
        try:
            max_output_tokens = int(os.getenv("MARS_MAX_OUTPUT_TOKENS", "1024"))
        except ValueError:
            max_output_tokens = 1024
        return cls(
            api_key=os.getenv("GEMINI_API_KEY", "").strip() or None,
            model=os.getenv("MARS_GEMINI_MODEL", "gemini-3.8-flash").strip() or "gemini-3.8-flash",
            max_output_tokens=max_output_tokens,
        )

    @property
    def configured(self) -> bool:
        return self.provider is not None

    def generate(
        self,
        prompt: str,
        requested_max_output_tokens: int | None = None,
        response_schema: dict[str, Any] | None = None,
    ) -> ProviderResult:
        if self.provider is None:
            raise ModelNotConfiguredError("Gemini is not configured.")
        max_output_tokens = self.max_output_tokens
        if requested_max_output_tokens is not None:
            max_output_tokens = min(max_output_tokens, requested_max_output_tokens)
        try:
            return self.provider.generate(prompt, self.model, max_output_tokens, response_schema)
        except ModelProviderError:
            raise
        except Exception as exc:
            raise ModelProviderError("Model provider request failed.") from exc
