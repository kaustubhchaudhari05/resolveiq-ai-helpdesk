"""Builds the configured LLM client. Switching provider or model is a .env change."""

from app.core.config import AiProvider, ConfigError, Settings
from app.infrastructure.llm.base import LlmClient
from app.infrastructure.llm.fake import FakeLlmClient
from app.infrastructure.llm.ollama import OllamaClient


def create_llm_client(settings: Settings) -> LlmClient:
    match settings.ai_provider:
        case AiProvider.FAKE:
            return FakeLlmClient(max_input_chars=settings.ai_max_input_chars)
        case AiProvider.OLLAMA:
            if settings.ai_model is None:  # Settings already refuse this.
                raise ConfigError("AI_MODEL is required when AI_PROVIDER=ollama")
            return OllamaClient(
                base_url=settings.ollama_base_url,
                model=settings.ai_model,
                timeout_seconds=settings.ai_timeout_seconds,
                max_output_tokens=settings.ai_max_output_tokens,
                max_input_chars=settings.ai_max_input_chars,
                max_retries=settings.ai_max_retries,
            )
