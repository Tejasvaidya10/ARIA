import json

import httpx
import pytest
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from services.llm.config import LLMSettings
from services.llm.core.schemas import SynthesisRequest
from services.llm.services import llm_gateway, tools
from services.llm.services.ollama_provider import OllamaProvider
from services.llm.services.orchestrator import run_synthesis
from services.llm.tests.conftest import NARRATIVE, Downstream


@pytest.fixture()
def spans(monkeypatch: pytest.MonkeyPatch) -> InMemorySpanExporter:
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    for module in (llm_gateway, tools):
        monkeypatch.setattr(module, "tracer", provider.get_tracer("test"))
    return exporter


async def synthesize(downstream: Downstream, settings: LLMSettings) -> None:
    request = SynthesisRequest(
        submission_id="s1",
        entity_summary={"PERSON": ["Jane Applicant"]},
        full_text="Jane Applicant, 12 Secret Street",
    )
    client = httpx.AsyncClient(transport=downstream)
    await run_synthesis(OllamaProvider(settings), request, client, settings)


async def test_llm_and_tool_spans(
    spans: InMemorySpanExporter, downstream: Downstream, settings: LLMSettings
) -> None:
    await synthesize(downstream, settings)
    by_name = {s.name: s for s in spans.get_finished_spans()}

    assert set(by_name) == {
        "execute_tool get_risk_prediction",
        "execute_tool get_similar_cases",
        "chat test-model",
    }
    llm = by_name["chat test-model"].attributes or {}
    assert llm["gen_ai.usage.input_tokens"] == 1000
    assert llm["gen_ai.usage.output_tokens"] == 200


async def test_spans_hold_no_applicant_or_prompt_text(
    spans: InMemorySpanExporter, downstream: Downstream, settings: LLMSettings
) -> None:
    downstream.replies["/search"] = lambda: httpx.Response(200, json={"results": "Jane"})
    downstream.replies["/api/generate"] = lambda: httpx.ReadTimeout("Jane")
    await synthesize(downstream, settings)

    dump = json.dumps([json.loads(s.to_json()) for s in spans.get_finished_spans()])
    assert trace.StatusCode.ERROR.name in dump
    for secret in ("Jane", "Secret Street", NARRATIVE[:20], "underwriting analyst"):
        assert secret not in dump
