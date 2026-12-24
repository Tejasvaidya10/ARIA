import time

import httpx
import structlog
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from prometheus_client import Counter, Histogram
from slowapi import Limiter
from slowapi.util import get_remote_address

from services.llm.api.dependencies import get_http_client, get_provider, get_settings
from services.llm.config import LLMSettings, configured_rate_limit
from services.llm.core.schemas import SynthesisRequest
from services.llm.services import audit, metrics
from services.llm.services.hallucination import detect_hallucinations
from services.llm.services.orchestrator import REJECTIONS, run_synthesis
from services.llm.services.provider import LLMProvider
from services.shared.exceptions import ScoringUnavailableError
from services.shared.schemas import SubmissionAnalysis

logger = structlog.get_logger()
limiter = Limiter(key_func=get_remote_address)
router = APIRouter(tags=["llm"])

_hallucination_checks = Counter(
    "aria_hallucination_checks_total",
    "Hallucination detection outcomes",
    ["detected"],
)
_hallucination_confidence = Histogram(
    "aria_hallucination_confidence",
    "Hallucination judge confidence scores",
    buckets=[0.5, 0.6, 0.7, 0.75, 0.8, 0.85, 0.9, 0.95, 1.0],
)


@router.post("/synthesize", response_model=SubmissionAnalysis)
@limiter.limit(configured_rate_limit)
async def synthesize(
    request: Request,
    body: SynthesisRequest,
    settings: LLMSettings = Depends(get_settings),
    provider: LLMProvider = Depends(get_provider),
    http_client: httpx.AsyncClient = Depends(get_http_client),
) -> SubmissionAnalysis | JSONResponse:
    start = time.perf_counter()

    await logger.ainfo(
        "synthesis_started",
        submission_id=body.submission_id,
        provider=settings.provider,
        entity_count=sum(len(v) for v in body.entity_summary.values()),
    )

    try:
        result = await run_synthesis(provider, body, http_client, settings)
    except ScoringUnavailableError as exc:
        metrics.syntheses.labels("failed").inc()
        await logger.aerror("synthesis_failed", error=str(exc), submission_id=body.submission_id)
        return JSONResponse(
            status_code=503,
            content={"error": "Risk scoring unavailable", "detail": str(exc)},
        )

    degraded = bool(result.degraded_reasons)
    # a rejected narrative is routine with a small model, so it can't share an
    # outcome with outages or it would keep their alert firing
    rejected_only = degraded and REJECTIONS.issuperset(result.degraded_reasons)
    outcome = "rejected" if rejected_only else "degraded" if degraded else "full"
    metrics.syntheses.labels(outcome).inc()
    for reason in result.degraded_reasons:
        metrics.degraded_reasons.labels(reason).inc()

    hallucination_check = None
    if settings.enable_hallucination_check and settings.anthropic_api_key and not degraded:
        hallucination_check = await detect_hallucinations(
            result.underwriter_narrative,
            body.entity_summary,
            result,
            settings.anthropic_api_key,
            settings.anthropic_model,
        )

    if hallucination_check is not None:
        _hallucination_checks.labels(detected=str(hallucination_check.detected).lower()).inc()
        _hallucination_confidence.observe(hallucination_check.confidence)

    elapsed_ms = round((time.perf_counter() - start) * 1000, 2)

    analysis = SubmissionAnalysis(
        submission_id=body.submission_id,
        risk_tier=result.risk_tier,
        risk_probability=result.risk_probability,
        predicted_claim_amount=result.predicted_claim_amount,
        key_risk_factors=result.key_risk_factors,
        underwriter_narrative=result.underwriter_narrative,
        similar_cases=result.similar_cases,
        confidence_score=result.confidence_score,
        processing_time_ms=elapsed_ms,
        hallucination_check=hallucination_check,
        degraded=degraded,
        degraded_reasons=result.degraded_reasons,
    )

    await logger.ainfo(
        "synthesis_complete",
        submission_id=body.submission_id,
        risk_tier=analysis.risk_tier,
        degraded=degraded,
        processing_time_ms=elapsed_ms,
    )

    await audit.record(analysis, settings.audit_log_path, settings.provider)

    return analysis
