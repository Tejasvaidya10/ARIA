"""What the API returns when the things behind it break."""

import asyncio
import json
import time
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from prometheus_client import REGISTRY
from reliability.faults.proxy import canned_reply

from services.llm.api.dependencies import get_http_client, get_provider, get_settings
from services.llm.api.routes import limiter
from services.llm.app import create_app
from services.llm.config import LLMSettings
from services.llm.services.ollama_provider import OllamaProvider
from services.llm.tests.conftest import NARRATIVE, SEARCH, Downstream

BODY = {"submission_id": "sub-1", "entity_summary": {"PERIL": ["fire"]}}


def metric(name: str, **labels: str) -> float:
    return REGISTRY.get_sample_value(name, labels) or 0.0


@pytest.fixture()
def api(downstream: Downstream, settings: LLMSettings, tmp_path: Path) -> Iterator[TestClient]:
    settings.audit_log_path = str(tmp_path / "audit.jsonl")
    provider = OllamaProvider(settings)
    client = httpx.AsyncClient(transport=downstream)
    app = create_app()
    app.dependency_overrides[get_provider] = lambda: provider
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_http_client] = lambda: client
    limiter.enabled = False
    with TestClient(app) as c:
        yield c
    limiter.enabled = True


def test_healthy_response_is_not_degraded(api: TestClient) -> None:
    cost = metric("aria_llm_estimated_cost_usd_total", priced_as="claude-sonnet-4-6")
    data = api.post("/synthesize", json=BODY).json()

    assert data["degraded"] is False
    assert data["underwriter_narrative"] == NARRATIVE
    added = metric("aria_llm_estimated_cost_usd_total", priced_as="claude-sonnet-4-6") - cost
    assert added == pytest.approx(1000 * 3e-6 + 200 * 15e-6)


@pytest.mark.parametrize(
    ("failure", "reason"),
    [
        (httpx.ConnectError("refused"), "llm_unreachable"),
        (httpx.ReadTimeout("slow"), "llm_timeout"),
        (httpx.Response(500), "llm_http_error"),
        (httpx.Response(200, text="not json"), "llm_bad_response"),
        (httpx.Response(200, json={"response": "ok"}), "llm_invalid_output"),
    ],
)
def test_llm_failure_serves_the_template(
    api: TestClient, downstream: Downstream, failure: httpx.Response | Exception, reason: str
) -> None:
    downstream.replies["/api/generate"] = lambda: failure
    resp = api.post("/synthesize", json=BODY)

    assert resp.status_code == 200
    data = resp.json()
    assert data["degraded"] is True
    assert data["degraded_reasons"] == [reason]
    assert data["risk_tier"] == "MODERATE"
    assert "Risk tier: MODERATE" in data["underwriter_narrative"]
    assert "POL-001" in data["underwriter_narrative"]


def test_a_rejected_narrative_is_not_counted_as_an_outage(
    api: TestClient, downstream: Downstream
) -> None:
    text = "The risk tier is LOW. I recommend approving this submission as it stands, today."
    downstream.replies["/api/generate"] = lambda: httpx.Response(200, json={"response": text})
    rejected = metric("aria_synthesis_total", outcome="rejected")
    degraded = metric("aria_synthesis_total", outcome="degraded")

    data = api.post("/synthesize", json=BODY).json()
    assert data["degraded_reasons"] == ["llm_score_mismatch"]
    assert metric("aria_synthesis_total", outcome="rejected") - rejected == 1
    assert metric("aria_synthesis_total", outcome="degraded") == degraded

    # with something else broken too, it is an outage
    downstream.replies["/search"] = lambda: httpx.Response(404)
    api.post("/synthesize", json=BODY)
    assert metric("aria_synthesis_total", outcome="degraded") - degraded == 1


def test_the_load_tests_canned_reply_is_accepted(api: TestClient, downstream: Downstream) -> None:
    downstream.replies["/api/generate"] = lambda: httpx.Response(
        200, json=canned_reply(json.dumps(downstream.bodies[-1]).encode())
    )
    data = api.post("/synthesize", json=BODY).json()
    assert data["degraded_reasons"] == []


def test_breaker_stops_calling_a_dead_llm(api: TestClient, downstream: Downstream) -> None:
    downstream.replies["/api/generate"] = lambda: httpx.ConnectError("refused")
    replies = [api.post("/synthesize", json=BODY).json() for _ in range(5)]

    assert all(r["degraded"] for r in replies)
    assert replies[-1]["degraded_reasons"] == ["llm_circuit_open"]
    assert downstream.calls.count("/api/generate") == 3


def test_missing_similar_cases_degrades_but_keeps_the_narrative(
    api: TestClient, downstream: Downstream
) -> None:
    downstream.replies["/search"] = lambda: httpx.Response(404)
    data = api.post("/synthesize", json=BODY).json()

    assert data["degraded_reasons"] == ["similar_cases_unavailable"]
    assert data["similar_cases"] == []
    assert data["underwriter_narrative"] == NARRATIVE


@pytest.mark.parametrize(
    "failure", [httpx.Response(404), httpx.Response(200, json={"risk_tier": "PURPLE"})]
)
def test_no_score_means_an_error_not_a_guess(
    api: TestClient, downstream: Downstream, failure: httpx.Response
) -> None:
    downstream.replies["/predict"] = lambda: failure
    resp = api.post("/synthesize", json=BODY)

    assert resp.status_code == 503
    assert "risk_tier" not in resp.json()
    assert "/api/generate" not in downstream.calls


def test_malformed_search_output_is_counted(api: TestClient, downstream: Downstream) -> None:
    before = metric("aria_tool_calls_total", tool="get_similar_cases", status="invalid")
    bad = {**SEARCH, "results": "none"}
    downstream.replies["/search"] = lambda: httpx.Response(200, json=bad)
    api.post("/synthesize", json=BODY)

    after = metric("aria_tool_calls_total", tool="get_similar_cases", status="invalid")
    assert after - before == 1


def test_slow_llm_is_cut_off_at_the_request_budget(settings: LLMSettings, tmp_path: Path) -> None:
    class SlowLLM(Downstream):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            if request.url.path == "/api/generate":
                await asyncio.sleep(30)
            return await super().handle_async_request(request)

    settings.request_budget = 1.5
    settings.audit_log_path = str(tmp_path / "audit.jsonl")
    app = create_app()
    provider = OllamaProvider(settings)
    app.dependency_overrides[get_provider] = lambda: provider
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_http_client] = lambda: httpx.AsyncClient(transport=SlowLLM())
    with TestClient(app) as c:
        start = time.perf_counter()
        data = c.post("/synthesize", json=BODY).json()

    assert time.perf_counter() - start < 1.5
    assert data["degraded_reasons"] == ["llm_timeout"]
