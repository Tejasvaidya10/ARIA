import httpx
from fastapi.testclient import TestClient

from services.llm.services.guardrails import Deadline
from services.llm.services.tools import ToolRunner

FIRE_SUBMISSION: dict[str, list[str]] = {
    "PERIL": ["fire", "smoke"],
    "MONEY": ["$75,000", "$500,000"],
    "COVERAGE_TYPE": ["commercial property"],
    "PROPERTY_TYPE": ["wood-frame office"],
    "INSURED_VALUE": ["$500,000"],
    "CLAIM_HISTORY": ["1 claim in 5 years, $75,000 total"],
}


class ServiceRouter(httpx.AsyncBaseTransport):
    """Routes LLM service's outbound httpx calls to in-process TestClients.

    Keyed by base URL (e.g. "http://localhost:8001"). Stores the headers
    of the most recent forwarded request for inspection in tests.
    """

    def __init__(self, routes: dict[str, TestClient]) -> None:
        self.routes = routes
        self.last_request_headers: dict[str, str] = {}

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        base = f"{request.url.scheme}://{request.url.host}:{request.url.port}"
        client = self.routes.get(base)
        if client is None:
            raise httpx.ConnectError(f"No test route configured for {base}")

        self.last_request_headers = dict(request.headers)
        response = client.request(
            method=request.method,
            url=request.url.path,
            content=request.content,
            headers=dict(request.headers),
        )
        return httpx.Response(
            status_code=response.status_code,
            headers=dict(response.headers),
            content=response.content,
        )


class PassthroughProvider:
    """LLM provider that calls real downstream tools but returns a canned narrative.

    Used in integration tests to exercise the full prediction + RAG pipeline
    without making any Claude API or Ollama calls.
    """

    async def write_narrative(
        self,
        entity_summary: dict[str, list[str]],
        full_text: str,
        tools: ToolRunner,
        deadline: Deadline,
    ) -> str:
        await tools.predict(entity_summary)
        await tools.find_similar(entity_summary)
        tier = tools.require_prediction().risk_tier.value
        return f"Integration test narrative. The risk tier is {tier}. " * 2
