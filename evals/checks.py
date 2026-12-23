"""Checks on one finished analysis. Each returns a list of problems, empty when it passes."""

import json
import re
from collections.abc import Callable
from typing import Any

from services.llm.services.case_labels import CITATION

TIERS = ("LOW", "MODERATE", "HIGH", "CRITICAL")
MONEY = re.compile(r"\$\s?(\d[\d,]*(?:\.\d+)?)\s?(k|m|thousand|million)?\b", re.IGNORECASE)
# Historical cases are numbered like 521585 or EDGAR-AIG-0200.
CASE_ID = re.compile(r"EDGAR-\w+-\d+|(?<![\d$,.])\d{6}(?![\d,.]\d|\d)", re.IGNORECASE)
SCALE = {"k": 1e3, "thousand": 1e3, "m": 1e6, "million": 1e6}

# Statements that give the submission as a whole a tier, not one risk factor.
_TIER = r"\**(low|moderate|medium|high|critical)\**"
TIER_CLAIMS = [
    re.compile(
        rf"risk (?:tier|level|rating|category)\W{{0,6}}(?:is|of|as|at)?\W{{0,4}}{_TIER}\b", re.I
    ),
    re.compile(
        rf"\b(?:rated|classified|categori[sz]ed|assessed)(?: as| at)?(?: an?)?\W{{0,4}}{_TIER}\b",
        re.I,
    ),
    re.compile(rf"\b{_TIER}[ -]risk (?:tier|submission|rating|level|category)\b", re.I),
]

Check = Callable[[dict[str, Any], dict[str, Any]], list[str]]


def follows_schema(case: dict[str, Any], analysis: dict[str, Any]) -> list[str]:
    problems = []
    if analysis["degraded"]:
        problems.append(f"degraded: {', '.join(analysis['degraded_reasons'])}")
    if not re.search(r"\b(approv\w+|declin\w+)", analysis["underwriter_narrative"], re.I):
        problems.append("no recommendation to approve or decline")
    return problems


def matches_the_score(case: dict[str, Any], analysis: dict[str, Any]) -> list[str]:
    text = analysis["underwriter_narrative"]
    actual = analysis["risk_tier"].lower()
    stated = {m.group(1).lower() for p in TIER_CLAIMS for m in p.finditer(text)}
    stated = {"moderate" if t == "medium" else t for t in stated}
    if wrong := stated - {actual}:
        return [f"says {', '.join(sorted(wrong))}, the model says {actual}"]
    if actual not in text.lower():
        return [f"never states the {actual} tier"]
    return []


def _amounts(text: str) -> set[float]:
    found = set()
    for number, unit in MONEY.findall(text):
        found.add(float(number.replace(",", "")) * SCALE.get(unit.lower(), 1))
    return found


def cites_only_known_facts(case: dict[str, Any], analysis: dict[str, Any]) -> list[str]:
    """Every case ID and dollar amount has to come from the input, the score or retrieval."""
    text = analysis["underwriter_narrative"]
    known_text = json.dumps([case["entity_summary"], case["full_text"], analysis["similar_cases"]])
    problems = []

    known_ids = {c["policy_id"].upper() for c in analysis["similar_cases"]}
    for cited in sorted({m.upper() for m in CASE_ID.findall(text)} - known_ids):
        problems.append(f"unknown case {cited}")

    # real labels were replaced with IDs, so any left over match no retrieved case
    unknown = {int(n) for c in CITATION.findall(text) for n in re.findall(r"\d+", c)}
    problems += [f"unknown case label {n}" for n in sorted(unknown)]

    known = _amounts(known_text) | {analysis["predicted_claim_amount"]}
    for amount in sorted(_amounts(text)):
        # allow rounding, e.g. $8,090.72 written as $8,100
        if not any(abs(amount - k) <= 0.01 * max(k, 100) for k in known):
            problems.append(f"unsupported amount ${amount:,.0f}")
    return problems


CHECKS: dict[str, Check] = {
    "schema": follows_schema,
    "matches_score": matches_the_score,
    "grounded": cites_only_known_facts,
}
