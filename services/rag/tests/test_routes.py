import pytest
from fastapi.testclient import TestClient

from services.rag.api.dependencies import get_index_manager
from services.rag.app import create_app
from services.rag.core.schemas import CaseRecord
from services.rag.services.embedder import embed_batch, entities_to_text, load_embedding_model
from services.rag.services.index_manager import FAISSIndexManager

# The lifespan loads the embedding model and FAISS index.
# If no index files exist on disk, the service starts with an empty index
# (which is fine -- search just returns no results).


@pytest.fixture(scope="module")
def client():  # type: ignore[no-untyped-def]
    app = create_app()
    with TestClient(app) as c:
        yield c


def test_health(client) -> None:  # type: ignore[no-untyped-def]
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["service"] == "rag"


def test_ready(client) -> None:  # type: ignore[no-untyped-def]
    resp = client.get("/ready")
    assert resp.status_code == 200


def test_search_returns_response(client) -> None:  # type: ignore[no-untyped-def]
    resp = client.post(
        "/search",
        json={
            "entity_summary": {
                "PERIL": ["fire"],
                "COVERAGE_TYPE": ["property"],
            },
            "top_k": 3,
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert "results" in data
    assert "total_indexed" in data
    assert "query_text" in data


def test_search_empty_entities(client) -> None:  # type: ignore[no-untyped-def]
    resp = client.post(
        "/search",
        json={"entity_summary": {}, "top_k": 5},
    )
    assert resp.status_code == 200
    assert resp.json()["query_text"] == "empty submission"


def test_metrics_endpoint(client) -> None:  # type: ignore[no-untyped-def]
    resp = client.get("/metrics")
    assert resp.status_code == 200


def test_embedding_cache_metrics_recorded(client: TestClient) -> None:
    payload = {
        "entity_summary": {"PERIL": ["fire"], "COVERAGE_TYPE": ["property"]},
        "top_k": 3,
    }
    client.post("/search", json=payload)
    client.post("/search", json=payload)
    resp = client.get("/metrics")
    assert "aria_embedding_cache_hits_total" in resp.text
    assert "aria_embedding_cache_misses_total" in resp.text


def test_rag_similarity_metric_recorded(client: TestClient) -> None:
    client.post(
        "/search",
        json={
            "entity_summary": {"PERIL": ["fire"], "COVERAGE_TYPE": ["property"]},
            "top_k": 3,
        },
    )
    resp = client.get("/metrics")
    assert "aria_rag_similarity" in resp.text


def test_names_and_dates_do_not_hide_similar_policies(
    client: TestClient, uploaded_entity_summary: dict[str, list[str]]
) -> None:
    policies = [
        {"INSURED_VALUE": [value], "DEDUCTIBLE": ["$1,000"], "CLAIM_HISTORY": [history]}
        for value, history in [
            ("$1,500,000", "2 claims in 4 years, $90,000 total"),
            ("$2,250,000", "1 claim in 4 years, $12,000 total"),
            ("$900,000", "4 claims in 4 years, $160,000 total"),
        ]
    ]
    # worded like the 10-K filings, which are mostly names and dates
    filings = [
        {
            "ORG": ["National Insurance Co.", "Property and Casualty Insurance", "FEMA"],
            "GPE": [place],
            "LOC": ["Gulf Coast"],
            "DATE": ["the last five years", "2022", "2024", "March 2025", "annual"],
            "MONEY": ["2,000,000", "350,000", "87,000", "8,500,000"],
            "CARDINAL": ["3", "2", "42"],
            "PERCENT": ["35%"],
        }
        for place in ("Houston", "Texas", "Florida")
    ]
    names = ["policy"] * len(policies) + ["filing"] * len(filings)
    cases = [
        CaseRecord(
            case_id=i,
            policy_id=f"{name}-{i}",
            summary="",
            outcome="",
            risk_tier="INFO",
            claim_amount=0,
        )
        for i, name in enumerate(names)
    ]
    model = load_embedding_model("all-MiniLM-L6-v2")
    manager = FAISSIndexManager(dimension=384)
    manager.add(embed_batch(model, [entities_to_text(c) for c in policies + filings]), cases)

    client.app.dependency_overrides[get_index_manager] = lambda: manager  # type: ignore[attr-defined]
    try:
        resp = client.post("/search", json={"entity_summary": uploaded_entity_summary, "top_k": 3})
    finally:
        client.app.dependency_overrides.clear()  # type: ignore[attr-defined]

    assert [r["policy_id"].split("-")[0] for r in resp.json()["results"]] == ["policy"] * 3
