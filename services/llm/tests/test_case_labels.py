import httpx
import pytest
from evals.checks import cites_only_known_facts

from services.llm.config import LLMSettings
from services.llm.core.schemas import SynthesisRequest
from services.llm.services.case_labels import CaseLabels
from services.llm.services.ollama_provider import OllamaProvider
from services.llm.services.orchestrator import run_synthesis
from services.llm.tests.conftest import Downstream

IDS = ["EDGAR-TRAVELERS-0912", "160120", "EDGAR-AIG-0139"]


@pytest.fixture
def labels() -> CaseLabels:
    labels = CaseLabels()
    assert [labels.label(i) for i in IDS] == ["Case 1", "Case 2", "Case 3"]
    return labels


@pytest.mark.parametrize(
    ("written", "restored"),
    [
        ("**Case 1**: a 10-K excerpt.", "**Case EDGAR-TRAVELERS-0912**: a 10-K excerpt."),
        ("Similar to case #2.", "Similar to case #160120."),
        (
            "Cases 1, 2, and 3 differ",
            "Cases EDGAR-TRAVELERS-0912, 160120, and EDGAR-AIG-0139 differ",
        ),
        ("Case 1 and Case 2", "Case EDGAR-TRAVELERS-0912 and Case 160120"),
        ("Case 1 had 2 claims in 2010", "Case EDGAR-TRAVELERS-0912 had 2 claims in 2010"),
        ("Case 7 and Case 0", "Case 7 and Case 0"),
        ("Cases 1 and 7", "Cases EDGAR-TRAVELERS-0912 and Case 7"),
        ("5 cases and 2 claims", "5 cases and 2 claims"),
        ("in case 1,200 claims arrive", "in case 1,200 claims arrive"),
    ],
)
def test_restores_real_ids(labels: CaseLabels, written: str, restored: str) -> None:
    assert labels.restore(written) == restored


def test_a_case_found_twice_keeps_its_label(labels: CaseLabels) -> None:
    assert labels.label("160120") == "Case 2"
    assert labels.label("new") == "Case 4"


async def test_model_sees_labels_and_the_reader_sees_ids(
    downstream: Downstream, settings: LLMSettings
) -> None:
    text = "The risk tier is MODERATE. Case 1 is close to this submission, and Case 4 is not. " * 2
    downstream.replies["/api/generate"] = lambda: httpx.Response(200, json={"response": text})
    request = SynthesisRequest(submission_id="s", entity_summary={"PERIL": ["fire"]})

    async with httpx.AsyncClient(transport=downstream) as client:
        result = await run_synthesis(OllamaProvider(settings), request, client, settings)

    prompt = downstream.bodies[-1]["prompt"]
    assert "Case 1" in prompt
    assert "POL-001" not in prompt
    assert "Case POL-001 is close" in result.underwriter_narrative

    # the case that was never retrieved still fails the evals
    case = {"entity_summary": request.entity_summary, "full_text": ""}
    problems = cites_only_known_facts(case, result.model_dump(mode="json"))
    assert problems == ["unknown case label 4"]


async def test_model_is_told_when_there_are_no_cases(
    downstream: Downstream, settings: LLMSettings
) -> None:
    downstream.replies["/search"] = lambda: httpx.Response(200, json={"results": []})
    request = SynthesisRequest(submission_id="s", entity_summary={})

    async with httpx.AsyncClient(transport=downstream) as client:
        await run_synthesis(OllamaProvider(settings), request, client, settings)

    sent = downstream.bodies[-1]
    assert "No similar cases were found" in sent["prompt"]
    # an example label here gets copied into the narrative
    assert "Case 1" not in sent["prompt"] + sent["system"]
