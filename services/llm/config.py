from functools import lru_cache

from pydantic_settings import SettingsConfigDict

from services.shared.config import BaseServiceSettings


class LLMSettings(BaseServiceSettings):
    model_config = SettingsConfigDict(
        env_prefix="LLM_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    service_name: str = "llm"
    provider: str = "ollama"

    # Anthropic (Claude)
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-sonnet-4-6-20250514"

    # Ollama (local dev)
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.2:3b"
    ollama_temperature: float = 0.2

    # Downstream service URLs
    prediction_service_url: str = "http://localhost:8001"
    rag_service_url: str = "http://localhost:8002"

    # Orchestration
    max_tool_rounds: int = 5
    rate_limit: str = "10/minute"
    enable_hallucination_check: bool = False
    audit_log_path: str = "data/audit/audit_trail.jsonl"

    # Time budget. The whole request has request_budget seconds, and each
    # downstream call gets the smaller of its own cap and what is left.
    request_budget: float = 30.0
    request_timeout: float = 30.0
    tool_timeout: float = 5.0

    # Retries and circuit breaker
    tool_max_attempts: int = 3
    llm_max_attempts: int = 2
    breaker_failure_threshold: int = 3
    breaker_recovery_seconds: float = 15.0
    max_output_tokens: int = 900

    # Cost estimates use these list prices whichever model actually ran
    # (https://platform.claude.com/docs/en/about-claude/pricing, 2026-12-23)
    priced_as: str = "claude-sonnet-4-6"
    price_input_per_mtok: float = 3.0
    price_output_per_mtok: float = 15.0


@lru_cache
def configured_rate_limit() -> str:
    """slowapi calls this without a request, so it can't go through app.state."""
    return LLMSettings().rate_limit
