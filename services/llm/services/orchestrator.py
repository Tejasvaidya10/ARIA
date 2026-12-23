import httpx
import structlog
from pydantic import ValidationError

from services.llm.config import LLMSettings
from services.llm.core.schemas import NarrativeOutput, SynthesisRequest, SynthesisResult
from services.llm.services.anthropic_provider import AnthropicProvider
from services.llm.services.fallback import template_narrative
from services.llm.services.guardrails import Deadline
from services.llm.services.llm_gateway import LLMCallError
from services.llm.services.ollama_provider import OllamaProvider
from services.llm.services.provider import LLMProvider
from services.llm.services.score_check import score_problems
from services.llm.services.tools import ToolRunner

logger = structlog.get_logger()

SCORE_MISMATCH = "llm_score_mismatch"


def get_provider(settings: LLMSettings) -> LLMProvider:
    """Create the appropriate LLM provider based on config.

    Set LLM_PROVIDER=anthropic for Claude (production) or
    LLM_PROVIDER=ollama for local development.
    """
    if settings.provider == "anthropic":
        return AnthropicProvider(settings)
    return OllamaProvider(settings)


async def run_synthesis(
    provider: LLMProvider,
    request: SynthesisRequest,
    http_client: httpx.AsyncClient,
    settings: LLMSettings,
) -> SynthesisResult:
    """Produce an analysis within the request budget.

    A missing narrative or missing similar cases degrade the result, and so
    does a narrative that doesn't match the score. A missing risk score fails it
    with ScoringUnavailableError.
    """
    deadline = Deadline(settings.request_budget)
    tools = ToolRunner(http_client, settings, deadline, request.submission_id)
    reasons: list[str] = []
    narrative: str | None = None

    try:
        text = await provider.write_narrative(
            request.entity_summary, request.full_text, tools, deadline
        )
        narrative = NarrativeOutput(text=tools.case_labels.restore(text)).text
    except LLMCallError as exc:
        reasons.append(f"llm_{exc.reason}")
    except ValidationError:
        reasons.append("llm_invalid_output")

    # Claude may stop, or fail, before it has asked for everything
    if tools.prediction is None:
        await tools.predict(request.entity_summary)
    prediction = tools.require_prediction()
    if not tools.search_attempted:
        await tools.find_similar(request.entity_summary)
    if tools.search is None:
        reasons.append("similar_cases_unavailable")

    if narrative is not None and (problems := score_problems(narrative, prediction.risk_tier)):
        await logger.awarning(
            "narrative_rejected", submission_id=request.submission_id, problems=problems
        )
        reasons.append(SCORE_MISMATCH)
        narrative = None
    if narrative is None:
        narrative = template_narrative(prediction, tools.search)
    if reasons:
        await logger.awarning("synthesis_degraded", reasons=reasons)

    return SynthesisResult(
        **prediction.model_dump(),
        underwriter_narrative=narrative,
        similar_cases=tools.search.results if tools.search else [],
        degraded_reasons=reasons,
    )
