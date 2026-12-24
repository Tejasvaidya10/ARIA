from pathlib import Path

import httpx
import pytest

from services.ingestion.services.text_extractor import extract_all_pages
from services.llm.config import LLMSettings
from services.llm.core.schemas import SynthesisRequest
from services.llm.services.amount_check import amount_problems
from services.llm.services.ollama_provider import OllamaProvider
from services.llm.services.orchestrator import run_synthesis
from services.llm.tests.conftest import Downstream
from services.shared.schemas import SimilarCase

ENTITIES = {
    "MONEY": ["2,000,000", "87,000"],
    "INSURED_VALUE": ["$1,200,000", "$350,000"],
    "CLAIM_HISTORY": ["3 claims in 5 years, $144,500 total"],
}
CASE = SimilarCase(
    policy_id="900001",
    similarity_score=0.8,
    summary="local government property, insured value $5,439,161, deductible $500",
    outcome="no claims in 2010",
)


@pytest.fixture(scope="module")
def sample() -> str:
    pages = extract_all_pages(Path("data/sample_submission.pdf").read_bytes())
    return "\n".join(text for _, text in pages)


def problems(text: str, full_text: str = "") -> list[str]:
    return amount_problems(text, ENTITIES, full_text, 3322.11, [CASE])


@pytest.mark.parametrize(
    "text",
    [
        "a total insured value of $1,550,000",
        "about $1.55M in property, or $1.55 million",
        "a total insured value of $1.6 million",
        "building cover of $1.2M and contents of $350k",
        "a predicted claim amount of $3,322.11, roughly $3,300",
        "$2,000,000 of liability cover",
        "past claims of $144,500, including $87,000 for a fire",
        "$6,550,000 of cover requested in total",
        "Case 900001 is insured for $5.4 million with a $500 deductible and $0 paid",
        "42 employees, 3 claims in 5 years and a SHAP value of -1.191",
    ],
)
def test_amounts_from_the_sources_pass(sample: str, text: str) -> None:
    assert problems(text, sample) == []


@pytest.mark.parametrize(
    ("text", "wrong"),
    [
        ("with a total insured value of $4,750,000.", "$4,750,000"),
        ("a total insured value of $4.75 million", "$4.75 million"),
        ("a total insured value of 4,750,000 dollars", "4,750,000 dollars"),
        ("a predicted claim amount of $3,322,110", "$3,322,110"),
        ("raise the deductible to $25,000", "$25,000"),
        ("insured for $1,250,000", "$1,250,000"),
        # adds up amounts that aren't listed together
        ("a combined $2,350,000", "$2,350,000"),
    ],
)
def test_other_amounts_are_found(sample: str, text: str, wrong: str) -> None:
    [problem] = problems(text, sample)
    assert problem.startswith(f"{wrong} is not")


def test_a_total_insured_value_leaves_out_liability_limits(sample: str) -> None:
    # $6,550,000 is all the cover requested
    text = "with a total insured value of $6,550,000 ($1,200,000 property and so on)"
    assert problems(text, sample) == ["$6,550,000 is not the total insured value"]
    assert problems("Case 900001 has a total insured value of $5,439,161.", sample) == []


async def test_the_model_is_given_the_total_insured_value(
    downstream: Downstream, settings: LLMSettings
) -> None:
    prompts = []
    for values in (["$1,200,000", "$350,000"], ["$1,200,000"]):
        request = SynthesisRequest(submission_id="s", entity_summary={"INSURED_VALUE": values})
        async with httpx.AsyncClient(transport=downstream) as client:
            await run_synthesis(OllamaProvider(settings), request, client, settings)
        prompts.append(downstream.bodies[-1]["prompt"])

    assert '"TOTAL_INSURED_VALUE": [\n    "$1,550,000"' in prompts[0]
    assert "TOTAL_INSURED_VALUE" not in prompts[1]


@pytest.mark.parametrize(
    "text", ["The insured value is $0, and the deductible is unknown.", "It has a $0 deductible."]
)
def test_a_missing_fact_is_not_zero(text: str) -> None:
    assert problems(text) == ["gives a missing amount as $0"]


def test_a_stated_zero_deductible_is_fine() -> None:
    assert problems("The deductible is $0.", "Deductible: $0") == []


async def test_a_made_up_total_is_replaced(
    downstream: Downstream, settings: LLMSettings, sample: str
) -> None:
    text = (
        "The risk tier is MODERATE. Acme Warehouse Corp. has a total insured value of "
        "$4,750,000. I recommend approving it with conditions."
    )
    downstream.replies["/api/generate"] = lambda: httpx.Response(200, json={"response": text})
    request = SynthesisRequest(submission_id="s", entity_summary=ENTITIES, full_text=sample)

    async with httpx.AsyncClient(transport=downstream) as client:
        result = await run_synthesis(OllamaProvider(settings), request, client, settings)

    assert result.degraded_reasons == ["llm_unsupported_amount"]
    assert "4,750,000" not in result.underwriter_narrative
