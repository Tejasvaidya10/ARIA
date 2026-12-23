import asyncio
import time

import httpx
import pytest

from services.llm.config import LLMSettings
from services.llm.services.guardrails import Deadline
from services.llm.services.tools import ToolRunner
from services.llm.tests.conftest import PREDICTION, Downstream
from services.shared.exceptions import ScoringUnavailableError


def make_runner(downstream: Downstream, settings: LLMSettings, budget: float = 30) -> ToolRunner:
    client = httpx.AsyncClient(transport=downstream)
    return ToolRunner(client, settings, Deadline(budget), "sub-1")


async def test_valid_output_is_kept(downstream: Downstream, settings: LLMSettings) -> None:
    tools = make_runner(downstream, settings)
    for_model = await tools.predict({"PERIL": ["fire"]})

    assert for_model["risk_tier"] == "MODERATE"
    assert tools.require_prediction().risk_probability == 0.45
    assert downstream.calls == ["/predict"]


async def test_model_is_told_when_a_score_has_no_factors(
    downstream: Downstream, settings: LLMSettings
) -> None:
    tools = make_runner(downstream, settings)
    assert "note" not in await tools.predict({})

    average = {**PREDICTION, "key_risk_factors": []}
    downstream.replies["/predict"] = lambda: httpx.Response(200, json=average)
    for_model = await tools.predict({})
    assert "This score is valid" in for_model["note"]
    assert "is_fallback" not in for_model


@pytest.mark.parametrize(
    "failure", [httpx.Response(503), httpx.ConnectError("down"), httpx.ReadTimeout("slow")]
)
async def test_temporary_failures_are_retried_then_reported(
    downstream: Downstream, settings: LLMSettings, failure: httpx.Response | Exception
) -> None:
    downstream.replies["/search"] = lambda: failure
    tools = make_runner(downstream, settings)

    assert (await tools.find_similar({}))["is_fallback"] is True
    assert tools.search is None
    assert len(downstream.calls) == settings.tool_max_attempts


async def test_retry_recovers(downstream: Downstream, settings: LLMSettings) -> None:
    answers = [httpx.Response(503), httpx.Response(200, json=PREDICTION)]
    downstream.replies["/predict"] = lambda: answers.pop(0)
    tools = make_runner(downstream, settings)

    await tools.predict({})
    assert tools.require_prediction().risk_tier == "MODERATE"


async def test_client_errors_are_not_retried(
    downstream: Downstream, settings: LLMSettings
) -> None:
    downstream.replies["/predict"] = lambda: httpx.Response(404)
    tools = make_runner(downstream, settings)

    await tools.predict({})
    assert len(downstream.calls) == 1


@pytest.mark.parametrize(
    "body",
    [
        {**PREDICTION, "risk_tier": "PURPLE"},
        {**PREDICTION, "risk_probability": 1.7},
        {"risk_tier": "LOW"},
        ["not", "an", "object"],
    ],
)
async def test_malformed_score_is_rejected(
    downstream: Downstream, settings: LLMSettings, body: object
) -> None:
    downstream.replies["/predict"] = lambda: httpx.Response(200, json=body)
    tools = make_runner(downstream, settings)

    result = await tools.predict({})
    assert "risk_tier" not in result
    with pytest.raises(ScoringUnavailableError):
        tools.require_prediction()


async def test_hanging_tool_stops_at_the_budget(settings: LLMSettings) -> None:
    class Hangs(Downstream):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            await asyncio.sleep(30)
            raise AssertionError("should have been cancelled")

    tools = make_runner(Hangs(), settings, budget=0.2)
    start = time.perf_counter()
    await tools.find_similar({})

    assert tools.search is None
    assert time.perf_counter() - start < 1


async def test_unknown_tool_returns_error(downstream: Downstream, settings: LLMSettings) -> None:
    result = await make_runner(downstream, settings).run("nonexistent_tool", {}, {})
    assert "error" in result
    assert downstream.calls == []


@pytest.mark.parametrize(
    "arguments", [{}, {"entity_summary": "fire"}, {"entity_summary": {"PERIL": ["flood"]}}]
)
async def test_score_uses_the_submission_not_the_models_copy(
    downstream: Downstream, settings: LLMSettings, arguments: dict[str, object]
) -> None:
    await make_runner(downstream, settings).run(
        "get_risk_prediction", arguments, {"PERIL": ["fire"]}
    )
    assert downstream.bodies == [{"submission_id": "sub-1", "entity_summary": {"PERIL": ["fire"]}}]
