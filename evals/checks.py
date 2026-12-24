"""Checks on one finished analysis. Each returns a list of problems, empty when it passes."""

import re
from collections.abc import Callable
from typing import Any

from services.llm.services.amount_check import amount_problems
from services.llm.services.case_labels import CITATION
from services.llm.services.score_check import score_problems
from services.shared.schemas import SimilarCase

# Historical cases are numbered like 521585 or EDGAR-AIG-0200.
CASE_ID = re.compile(r"EDGAR-\w+-\d+|(?<![\d$,.])\d{6}(?![\d,.]\d|\d)", re.IGNORECASE)

Check = Callable[[dict[str, Any], dict[str, Any]], list[str]]


def follows_schema(case: dict[str, Any], analysis: dict[str, Any]) -> list[str]:
    problems = []
    if analysis["degraded"]:
        problems.append(f"degraded: {', '.join(analysis['degraded_reasons'])}")
    if not re.search(r"\b(approv\w+|declin\w+)", analysis["underwriter_narrative"], re.I):
        problems.append("no recommendation to approve or decline")
    return problems


def matches_the_score(case: dict[str, Any], analysis: dict[str, Any]) -> list[str]:
    return score_problems(analysis["underwriter_narrative"], analysis["risk_tier"])


def cites_only_known_facts(case: dict[str, Any], analysis: dict[str, Any]) -> list[str]:
    """Every case ID and dollar amount has to come from the input, the score or retrieval."""
    text = analysis["underwriter_narrative"]
    problems = []

    known_ids = {c["policy_id"].upper() for c in analysis["similar_cases"]}
    for cited in sorted({m.upper() for m in CASE_ID.findall(text)} - known_ids):
        problems.append(f"unknown case {cited}")

    # real labels were replaced with IDs, so any left over match no retrieved case
    unknown = {int(n) for c in CITATION.findall(text) for n in re.findall(r"\d+", c)}
    problems += [f"unknown case label {n}" for n in sorted(unknown)]

    return problems + amount_problems(
        text,
        case["entity_summary"],
        case["full_text"],
        analysis["predicted_claim_amount"],
        [SimilarCase(**c) for c in analysis["similar_cases"]],
    )


CHECKS: dict[str, Check] = {
    "schema": follows_schema,
    "matches_score": matches_the_score,
    "grounded": cites_only_known_facts,
}
