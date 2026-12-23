from pydantic import BaseModel, Field

from services.shared.schemas import RiskFactor, RiskTier, SimilarCase


class SynthesisRequest(BaseModel):
    submission_id: str
    entity_summary: dict[str, list[str]]
    full_text: str = ""


class PredictionOutput(BaseModel):
    """What the prediction service has to return before we trust it."""

    risk_tier: RiskTier
    risk_probability: float = Field(ge=0.0, le=1.0)
    predicted_claim_amount: float = Field(allow_inf_nan=False)
    key_risk_factors: list[RiskFactor]
    confidence_score: float = Field(ge=0.0, le=1.0)


class SearchOutput(BaseModel):
    """What the RAG service has to return before we trust it."""

    results: list[SimilarCase]


class NarrativeOutput(BaseModel, str_strip_whitespace=True):
    text: str = Field(min_length=80, max_length=20_000)


class SynthesisResult(BaseModel):
    """Internal result of a synthesis run.

    The route handler wraps this into SubmissionAnalysis by adding
    submission_id and processing_time_ms.
    """

    risk_tier: RiskTier
    risk_probability: float = Field(ge=0.0, le=1.0)
    predicted_claim_amount: float
    key_risk_factors: list[RiskFactor]
    underwriter_narrative: str
    similar_cases: list[SimilarCase]
    confidence_score: float = Field(ge=0.0, le=1.0)
    degraded_reasons: list[str] = []
