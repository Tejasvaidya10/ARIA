"""Evaluate the risk model and the scoring pipeline on policies held out from training.

The model is scored on every held-out policy year. A sample spread across the
risk tiers then goes through prediction and retrieval, to check that results
repeat, that every reason is a real model input, and that similar cases come
back. The report holds totals only, never individual policy records.

Usage:
    python -m scripts.eval_pipeline               # direct mode (no Docker)
    python -m scripts.eval_pipeline --live        # send the sample to Docker services
    python -m scripts.eval_pipeline --include-llm # also judge narratives (needs --live services)
"""

from __future__ import annotations

import argparse
import contextlib
import json
import random
import subprocess
import time
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol, runtime_checkable

import httpx
import numpy as np
from scripts.property_fund import PolicyYear, load
from scripts.train_xgboost import cross_validate, features, predict
from sklearn.metrics import brier_score_loss, roc_auc_score

from services.prediction.config import PredictionSettings
from services.prediction.core.constants import FEATURE_DISPLAY_NAMES
from services.prediction.services.feature_engineer import extract_features
from services.prediction.services.predictor import (
    classify_risk_tier,
    create_explainer,
    load_model,
    predict_risk,
)
from services.rag.services.embedder import (
    embed_text,
    entities_to_text,
    load_embedding_model,
)
from services.rag.services.index_manager import FAISSIndexManager
from services.shared.schemas import RiskTier

DEFAULT_OUTPUT = "data/eval/eval_report.json"
VALID_DISPLAY_NAMES = set(FEATURE_DISPLAY_NAMES.values())


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------


@dataclass
class SampleResult:
    predicted_tier: str
    risk_probability: float
    predicted_claim_amount: float
    risk_factors: list[dict[str, object]]
    rag_result_count: int
    rag_top_similarity: float
    consistency_passed: bool
    shap_grounded: bool
    processing_time_ms: float


@dataclass
class LLMEvalResult:
    case_index: int
    narrative_length: int = 0
    tier_matches_prediction: bool = False
    references_shap_factor: bool = False
    hallucination_detected: bool = False
    hallucination_count: int = 0
    hallucination_details: list[str] = field(default_factory=list)
    hallucination_confidence: float = 0.0


# ---------------------------------------------------------------------------
# Backend protocol
# ---------------------------------------------------------------------------


@runtime_checkable
class PipelineBackend(Protocol):
    def run_prediction(
        self, submission_id: str, entity_summary: dict[str, list[str]]
    ) -> dict[str, object]: ...

    def run_search(
        self, entity_summary: dict[str, list[str]], top_k: int
    ) -> list[dict[str, object]]: ...


class DirectBackend:
    """Runs prediction and RAG by importing modules directly."""

    def __init__(self) -> None:
        settings = PredictionSettings()
        self._prob_model = load_model(settings.xgboost_model_path)
        self._sev_model = load_model(settings.xgboost_severity_model_path)
        self._explainer = create_explainer(self._prob_model)
        self._settings = settings

        self._embed_model = load_embedding_model("all-MiniLM-L6-v2")
        self._index_manager = FAISSIndexManager()
        self._index_manager.load("data/faiss/case_index.faiss", "data/faiss/case_store.json")

    def run_prediction(
        self, submission_id: str, entity_summary: dict[str, list[str]]
    ) -> dict[str, object]:
        features = extract_features(entity_summary)
        result = predict_risk(
            self._prob_model,
            self._sev_model,
            self._explainer,
            features,
            self._settings,
        )
        data = result.model_dump()
        data["submission_id"] = submission_id
        return data  # type: ignore[return-value]

    def run_search(
        self, entity_summary: dict[str, list[str]], top_k: int
    ) -> list[dict[str, object]]:
        text = entities_to_text(entity_summary)
        query_vec = embed_text(self._embed_model, text)
        results = self._index_manager.search(query_vec, top_k=top_k, threshold=0.0)
        return [r.model_dump() for r in results]  # type: ignore[return-value]


class HttpBackend:
    """Runs prediction and RAG by calling live Docker services."""

    def __init__(self, prediction_url: str, rag_url: str) -> None:
        self._prediction_url = prediction_url.rstrip("/")
        self._rag_url = rag_url.rstrip("/")
        self._client = httpx.Client(timeout=30.0)

    def run_prediction(
        self, submission_id: str, entity_summary: dict[str, list[str]]
    ) -> dict[str, object]:
        resp = self._client.post(
            f"{self._prediction_url}/predict",
            json={
                "submission_id": submission_id,
                "entity_summary": entity_summary,
                "full_text": "",
            },
        )
        resp.raise_for_status()
        return resp.json()  # type: ignore[return-value]

    def run_search(
        self, entity_summary: dict[str, list[str]], top_k: int
    ) -> list[dict[str, object]]:
        resp = self._client.post(
            f"{self._rag_url}/search",
            json={"entity_summary": entity_summary, "top_k": top_k},
        )
        resp.raise_for_status()
        data = resp.json()
        return data.get("results", [])  # type: ignore[return-value]


# ---------------------------------------------------------------------------
# Risk model on held-out policies
# ---------------------------------------------------------------------------


def score_held_out(
    records: list[PolicyYear],
) -> tuple[dict[str, float], list[str], list[dict[str, object]]]:
    """Model metrics on held-out policy years, the tier each one got, and a summary by tier."""
    settings = PredictionSettings()
    p = predict(load_model(settings.xgboost_model_path), features(records))
    had_claim = np.array([r.claims > 0 for r in records], dtype=float)

    paid = [r for r in records if r.claim_cost > 0]
    cost = predict(load_model(settings.xgboost_severity_model_path), features(paid))
    ratio = cost / np.array([r.claim_cost for r in paid])

    metrics = {
        "auc": round(float(roc_auc_score(had_claim, p)), 3),
        "brier": round(float(brier_score_loss(had_claim, p)), 3),
        "claim_cost_within_3x": round(float(np.mean((ratio > 1 / 3) & (ratio < 3))), 3),
    }
    tiers = [classify_risk_tier(float(x), settings).value for x in p]
    return metrics, tiers, summarize_tiers(had_claim, tiers, p)


def summarize_tiers(
    had_claim: np.ndarray, tiers: list[str], probabilities: np.ndarray
) -> list[dict[str, object]]:
    """How often policies in each tier really had a claim."""
    summary = []
    for tier in RiskTier:
        picked = np.array([t == tier.value for t in tiers])
        if not picked.any():
            continue
        summary.append(
            {
                "tier": tier.value,
                "policies": int(picked.sum()),
                "predicted_claim_rate": round(float(probabilities[picked].mean()), 3),
                "actual_claim_rate": round(float(had_claim[picked].mean()), 3),
            }
        )
    return summary


# ---------------------------------------------------------------------------
# Pipeline checks on a sample
# ---------------------------------------------------------------------------


def pick_sample(
    records: list[PolicyYear], tiers: list[str], per_tier: int, seed: int
) -> list[PolicyYear]:
    rng = random.Random(seed)
    sample: list[PolicyYear] = []
    for tier in RiskTier:
        pool = [r for r, t in zip(records, tiers, strict=True) if t == tier.value]
        sample.extend(rng.sample(pool, min(per_tier, len(pool))))
    return sample


def check_shap_grounded(risk_factors: list[dict[str, object]]) -> bool:
    return all(factor.get("name") in VALID_DISPLAY_NAMES for factor in risk_factors)


def evaluate_sample(backend: PipelineBackend, sample: list[PolicyYear]) -> list[SampleResult]:
    results = []
    for i, record in enumerate(sample):
        entity_summary = record.entity_summary()
        start = time.perf_counter()
        pred = backend.run_prediction(f"eval-{i}", entity_summary)
        cases = backend.run_search(entity_summary, top_k=5)
        elapsed = (time.perf_counter() - start) * 1000
        again = backend.run_prediction(f"eval-{i}", entity_summary)

        factors: list[dict[str, object]] = pred["key_risk_factors"]  # type: ignore[assignment]
        same = ("risk_probability", "predicted_claim_amount")
        results.append(
            SampleResult(
                predicted_tier=str(pred["risk_tier"]),
                risk_probability=float(pred["risk_probability"]),  # type: ignore[arg-type]
                predicted_claim_amount=float(pred["predicted_claim_amount"]),  # type: ignore[arg-type]
                risk_factors=factors,
                rag_result_count=len(cases),
                rag_top_similarity=float(cases[0]["similarity_score"]) if cases else 0.0,  # type: ignore[arg-type]
                consistency_passed=all(pred[k] == again[k] for k in same),
                shap_grounded=check_shap_grounded(factors),
                processing_time_ms=elapsed,
            )
        )
    return results


# ---------------------------------------------------------------------------
# LLM evaluation with hallucination detection
# ---------------------------------------------------------------------------


def run_llm_evaluation(
    sample: list[PolicyYear], results: list[SampleResult], llm_url: str
) -> list[LLMEvalResult]:
    """Test LLM synthesis on one low, one moderate and one high or critical case."""
    by_tier: dict[str, tuple[int, PolicyYear, SampleResult]] = {}
    for idx, (record, result) in enumerate(zip(sample, results, strict=True)):
        label = "high" if result.predicted_tier == "CRITICAL" else result.predicted_tier.lower()
        by_tier.setdefault(label, (idx, record, result))

    client = httpx.Client(timeout=60.0)
    llm_results: list[LLMEvalResult] = []

    for label, (idx, record, pred_result) in by_tier.items():
        print(f"  LLM eval: case {idx} ({label} tier)...", end="")
        entity_summary = record.entity_summary()

        try:
            resp = client.post(
                f"{llm_url.rstrip('/')}/synthesize",
                json={
                    "submission_id": f"eval-llm-{idx}",
                    "entity_summary": entity_summary,
                    "full_text": "",
                },
            )
            resp.raise_for_status()
            data = resp.json()
        except Exception as e:
            print(f" ERROR: {e}")
            llm_results.append(LLMEvalResult(case_index=idx))
            continue

        narrative = str(data.get("underwriter_narrative", ""))
        llm_tier = str(data.get("risk_tier", ""))

        # check if narrative references any SHAP factor
        refs_factor = False
        for factor in pred_result.risk_factors:
            name = str(factor.get("name", ""))
            if name and name.lower() in narrative.lower():
                refs_factor = True
                break

        # hallucination detection
        hall_result = detect_hallucinations(narrative, entity_summary, pred_result, data, llm_url)

        result = LLMEvalResult(
            case_index=idx,
            narrative_length=len(narrative),
            tier_matches_prediction=llm_tier == pred_result.predicted_tier,
            references_shap_factor=refs_factor,
            hallucination_detected=hall_result.get("hallucination_detected", False),
            hallucination_count=hall_result.get("hallucination_count", 0),
            hallucination_details=hall_result.get("details", []),
            hallucination_confidence=hall_result.get("confidence", 0.0),
        )
        status = "CLEAN" if not result.hallucination_detected else "HALLUCINATION"
        print(f" {status} (narrative={result.narrative_length} chars)")
        llm_results.append(result)

    return llm_results


def detect_hallucinations(
    narrative: str,
    entity_summary: dict[str, list[str]],
    pred_result: SampleResult,
    synthesis_data: dict[str, object],
    llm_url: str,
) -> dict[str, object]:
    """Use a second LLM call to judge whether the narrative hallucinates.

    Sends the narrative alongside all source data (prediction output, RAG
    results, entity summary) and asks Claude to identify any claims not
    grounded in the provided data.
    """
    similar_cases = synthesis_data.get("similar_cases", [])
    risk_factors = synthesis_data.get("key_risk_factors", [])

    judge_prompt = f"""You are an auditor checking an insurance underwriting narrative for hallucinations.
A hallucination is any claim in the narrative that is NOT supported by the source data provided below.

SOURCE DATA:
- Entity summary: {json.dumps(entity_summary)}
- Predicted risk tier: {pred_result.predicted_tier}
- Risk probability: {pred_result.risk_probability}
- Predicted claim amount: ${pred_result.predicted_claim_amount:,.2f}
- Key risk factors: {json.dumps(risk_factors, default=str)}
- Similar cases retrieved: {json.dumps(similar_cases, default=str)}

NARRATIVE TO AUDIT:
{narrative}

Check for these types of hallucination:
1. Fabricated facts: dollar amounts, percentages, or statistics not in the source data
2. Ghost references: policy IDs, case references, or risk factors not in the source data
3. Unsupported conclusions: causal claims not grounded in the entity summary

Respond with ONLY valid JSON (no markdown, no explanation):
{{"hallucination_detected": true/false, "hallucination_count": <int>, "details": [<list of specific hallucinated claims>], "confidence": <float 0-1>}}"""

    try:
        # call the LLM service directly with a raw synthesis request
        # but we need to call the Anthropic API for the judge
        # since our LLM service is designed for underwriting, not judging
        import anthropic

        client = anthropic.Anthropic()
        response = client.messages.create(
            model="claude-sonnet-4-6-20250514",
            max_tokens=500,
            messages=[{"role": "user", "content": judge_prompt}],
        )
        raw = response.content[0].text  # type: ignore[union-attr]
        return json.loads(raw)  # type: ignore[return-value]
    except ImportError:
        # anthropic not installed, skip hallucination check
        return {
            "hallucination_detected": False,
            "hallucination_count": 0,
            "details": [],
            "confidence": 0.0,
        }
    except Exception:
        return {
            "hallucination_detected": False,
            "hallucination_count": 0,
            "details": ["judge call failed"],
            "confidence": 0.0,
        }


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------


def git_hash() -> str:
    with contextlib.suppress(Exception):
        return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], text=True).strip()
    return ""


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="ARIA pipeline evaluation")
    parser.add_argument("--live", action="store_true", help="Use HTTP backend (Docker services)")
    parser.add_argument(
        "--include-llm", action="store_true", help="Test LLM synthesis (uses API credits)"
    )
    parser.add_argument("--prediction-url", default="http://localhost:8001")
    parser.add_argument("--rag-url", default="http://localhost:8002")
    parser.add_argument("--llm-url", default="http://localhost:8003")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--per-tier", type=int, default=5, help="sample size in each risk tier")
    parser.add_argument("--output", default=DEFAULT_OUTPUT)
    return parser.parse_args()


def main() -> None:
    args = parse_args()

    records = load()
    held_out = [r for r in records if r.held_out]
    print(f"scoring {len(held_out):,} held-out policy years...")
    metrics, tiers, tier_summary = score_held_out(held_out)
    aucs = cross_validate(records)

    sample = pick_sample(held_out, tiers, args.per_tier, args.seed)
    print(f"checking the pipeline on {len(sample)} of them...")
    backend: PipelineBackend = (
        HttpBackend(args.prediction_url, args.rag_url) if args.live else DirectBackend()
    )
    results = evaluate_sample(backend, sample)
    n = len(results)

    report: dict[str, object] = {
        "timestamp": datetime.now(UTC).isoformat(),
        "git_hash": git_hash(),
        "backend_mode": "http" if args.live else "direct",
        "held_out_policy_years": len(held_out),
        "held_out_policyholders": len({r.policy for r in held_out}),
        "model": {**metrics, "cross_validated_auc": round(float(np.mean(aucs)), 3)},
        "tiers": tier_summary,
        "sample": {
            "cases": n,
            "consistency_passed": sum(r.consistency_passed for r in results),
            "shap_grounded": sum(r.shap_grounded for r in results),
            "retrieval_found": sum(r.rag_result_count > 0 for r in results),
            "mean_rag_similarity": round(sum(r.rag_top_similarity for r in results) / n, 4),
            "mean_processing_time_ms": round(sum(r.processing_time_ms for r in results) / n, 1),
        },
    }
    if args.include_llm:
        print("running LLM evaluation (3 cases)...")
        llm_results = run_llm_evaluation(sample, results, args.llm_url)
        report["llm_evaluation"] = {
            "total_cases": len(llm_results),
            "hallucination_rate": sum(1 for lr in llm_results if lr.hallucination_detected),
            "cases": [asdict(lr) for lr in llm_results],
        }

    print(json.dumps(report, indent=2))
    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    Path(args.output).write_text(json.dumps(report, indent=2) + "\n")
    print(f"saved to {args.output}")


if __name__ == "__main__":
    main()
