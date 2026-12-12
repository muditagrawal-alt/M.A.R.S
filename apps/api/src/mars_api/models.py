from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Protocol

from pydantic import BaseModel, Field


class GenerateRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=16_000)
    max_output_tokens: int | None = Field(default=None, ge=1, le=32_768)


class TokenUsage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0


class GenerateResponse(BaseModel):
    request_id: str
    provider: str
    model: str
    text: str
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
    def generate(self, prompt: str, model: str, max_output_tokens: int) -> ProviderResult: ...


class ModelNotConfiguredError(Exception):
    pass


class ModelProviderError(Exception):
    pass


class GeminiProvider:
    def __init__(self, api_key: str) -> None:
        self.api_key = api_key
        self._client = None

    def generate(self, prompt: str, model: str, max_output_tokens: int) -> ProviderResult:
        try:
            from google import genai

            if self._client is None:
                self._client = genai.Client(api_key=self.api_key)
            interaction = self._client.interactions.create(
                model=model,
                input=prompt,
                generation_config={"max_output_tokens": max_output_tokens},
                store=False,
            )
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

    def generate(self, prompt: str, requested_max_output_tokens: int | None = None) -> ProviderResult:
        if self.provider is None:
            raise ModelNotConfiguredError("Gemini is not configured.")
        max_output_tokens = self.max_output_tokens
        if requested_max_output_tokens is not None:
            max_output_tokens = min(max_output_tokens, requested_max_output_tokens)
        try:
            return self.provider.generate(prompt, self.model, max_output_tokens)
        except ModelProviderError:
            raise
        except Exception as exc:
            raise ModelProviderError("Model provider request failed.") from exc
