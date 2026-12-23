import httpx
import pytest
from fastapi.testclient import TestClient

from services.llm.api.dependencies import get_http_client, get_provider
from services.llm.api.routes import limiter
from services.llm.app import create_app
from services.llm.config import configured_rate_limit
from services.llm.tests.conftest import Downstream, FakeLLMProvider


def test_rate_limit_comes_from_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_RATE_LIMIT", "2/minute")
    configured_rate_limit.cache_clear()
    limiter.reset()

    app = create_app()
    app.dependency_overrides[get_provider] = FakeLLMProvider
    app.dependency_overrides[get_http_client] = lambda: httpx.AsyncClient(transport=Downstream())
    body = {"submission_id": "rl", "entity_summary": {"PERIL": ["fire"]}}
    with TestClient(app) as c:
        codes = [c.post("/synthesize", json=body).status_code for _ in range(3)]

    configured_rate_limit.cache_clear()
    limiter.reset()
    assert codes == [200, 200, 429]
