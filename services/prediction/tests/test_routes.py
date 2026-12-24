import pytest
from fastapi.testclient import TestClient

from services.prediction.app import create_app


@pytest.fixture(scope="module")
def client():  # type: ignore[no-untyped-def]
    app = create_app()
    with TestClient(app) as c:
        yield c


def test_health(client) -> None:  # type: ignore[no-untyped-def]
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["service"] == "prediction"


def test_ready(client) -> None:  # type: ignore[no-untyped-def]
    resp = client.get("/ready")
    assert resp.status_code == 200


def test_predict_with_entities(client) -> None:  # type: ignore[no-untyped-def]
    resp = client.post(
        "/predict",
        json={
            "submission_id": "test-123",
            "entity_summary": {
                "PERIL": ["fire", "flood"],
                "PROPERTY_TYPE": ["wood-frame residential"],
                "INSURED_VALUE": ["$500,000"],
                "DEDUCTIBLE": ["$1,000"],
                "CLAIM_HISTORY": ["1 claim in 5 years, $20,000 total"],
            },
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["submission_id"] == "test-123"
    assert data["risk_tier"] in ["LOW", "MODERATE", "HIGH", "CRITICAL"]
    assert 0.0 <= data["risk_probability"] <= 1.0
    assert data["predicted_claim_amount"] >= 0.0
    assert len(data["key_risk_factors"]) > 0
    assert data["processing_time_ms"] > 0


def test_predict_empty_entities(client) -> None:  # type: ignore[no-untyped-def]
    resp = client.post(
        "/predict",
        json={
            "submission_id": "test-empty",
            "entity_summary": {},
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["submission_id"] == "test-empty"


def test_metrics_endpoint(client) -> None:  # type: ignore[no-untyped-def]
    resp = client.get("/metrics")
    assert resp.status_code == 200


def test_risk_tier_metric_recorded(client: TestClient) -> None:
    client.post(
        "/predict",
        json={
            "submission_id": "metrics-test",
            "entity_summary": {
                "PERIL": ["fire"],
                "INSURED_VALUE": ["$500,000"],
            },
        },
    )
    resp = client.get("/metrics")
    assert "aria_risk_tier_total" in resp.text


def test_shap_cache_metrics_recorded(client: TestClient) -> None:
    payload = {
        "submission_id": "cache-test",
        "entity_summary": {
            "PERIL": ["fire"],
            "INSURED_VALUE": ["$500,000"],
        },
    }
    client.post("/predict", json=payload)
    client.post("/predict", json=payload)
    resp = client.get("/metrics")
    assert "aria_shap_cache_hits_total" in resp.text
    assert "aria_shap_cache_misses_total" in resp.text
