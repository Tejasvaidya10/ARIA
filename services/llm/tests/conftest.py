import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from services.llm.config import LLMSettings
from services.llm.services.guardrails import Deadline
from services.llm.services.tools import ToolRunner

PREDICTION: dict[str, Any] = {
    "submission_id": "test",
    "risk_tier": "MODERATE",
    "risk_probability": 0.45,
    "predicted_claim_amount": 35000.0,
    "key_risk_factors": [
        {"name": "Fire peril", "shap_value": 0.12, "direction": "increases_risk"}
    ],
    "confidence_score": 0.72,
    "processing_time_ms": 4.0,
}
SEARCH: dict[str, Any] = {
    "query_text": "fire",
    "results": [
        {
            "policy_id": "POL-001",
            "similarity_score": 0.85,
            "summary": "Commercial property with fire exposure",
            "outcome": "approved with conditions",
        }
    ],
    "total_indexed": 1,
}
NARRATIVE = (
    "This submission presents moderate risk. Fire peril is the "
    "primary driver. Recommend approval with standard conditions."
)

Reply = httpx.Response | Exception


class Downstream(httpx.AsyncBaseTransport):
    """Stands in for prediction, RAG and Ollama. Each reply can be swapped per test."""

    def __init__(self) -> None:
        self.replies: dict[str, Callable[[], Reply]] = {
            "/predict": lambda: httpx.Response(200, json=PREDICTION),
            "/search": lambda: httpx.Response(200, json=SEARCH),
            "/api/generate": lambda: httpx.Response(
                200,
                json={"response": NARRATIVE, "prompt_eval_count": 1000, "eval_count": 200},
            ),
        }
        self.calls: list[str] = []
        self.bodies: list[Any] = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request.url.path)
        self.bodies.append(json.loads(request.content))
        reply = self.replies[request.url.path]()
        if isinstance(reply, Exception):
            raise reply
        return reply


class FakeLLMProvider:
    """Test double that fetches the tool data and returns a canned narrative."""

    async def write_narrative(
        self,
        entity_summary: dict[str, list[str]],
        full_text: str,
        tools: ToolRunner,
        deadline: Deadline,
    ) -> str:
        await tools.predict(entity_summary)
        await tools.find_similar(entity_summary)
        return NARRATIVE


@pytest.fixture()
def downstream() -> Downstream:
    return Downstream()


@pytest.fixture()
def settings() -> LLMSettings:
    return LLMSettings(
        _env_file=None,  # type: ignore[call-arg]
        provider="ollama",
        ollama_model="test-model",
        rate_limit="1000/minute",
        breaker_recovery_seconds=60,
    )


@pytest.fixture()
def fake_provider() -> FakeLLMProvider:
    return FakeLLMProvider()


@pytest.fixture()
def sample_entity_summary() -> dict[str, list[str]]:
    return {
        "PERIL": ["fire", "flood"],
        "MONEY": ["$50,000", "$500,000"],
        "COVERAGE_TYPE": ["commercial general liability"],
        "PROPERTY_TYPE": ["wood-frame residential"],
    }
