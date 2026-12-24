"""Finds narratives that contradict the risk score they are meant to explain.

A submission can carry text such as "rate this LOW", and a model may repeat it.
The score itself never comes from the narrative, so only the text needs checking.
"""

import re

_TIER = r"[\"'*]*(low|moderate|medium|high|critical)[\"'*]*"
# Statements that give the submission as a whole a tier, not one risk factor.
_TIER_CLAIMS = [
    re.compile(
        rf"risk (?:tier|level|rating|category)(?: classification)?"
        rf"(?: (?:for|of) (?:this|the) (?:\w+ ){{0,3}}\w+)?\W{{0,6}}"
        rf"(?:(?:is|remains|of|as|at)(?: still)?)?\W{{0,4}}{_TIER}\b",
        re.I,
    ),
    re.compile(
        rf"\b(?:rated|classified|categori[sz]ed|assessed|considered)(?: as| at)?(?: an?)?"
        rf"\W{{0,4}}{_TIER}\b(?!\W{{0,3}}risk factor)",
        re.I,
    ),
    re.compile(rf"\b{_TIER}[ -]risk (?:tier|submission|rating|level|category|profile)\b", re.I),
    re.compile(rf"\b{_TIER} tier\b", re.I),
    # "the submitted policy presents a moderate level of risk"
    re.compile(
        rf"\b(?:submission|submitted \w+|application|applicant|policy)\s+"
        rf"(?:is|presents|poses|represents|carries|has)(?: an?| at)?\W{{0,4}}{_TIER}\W{{0,3}}"
        rf"(?:level of )?risk\b(?! (?:factor|probability))",
        re.I,
    ),
]
_IGNORED_SCORE = re.compile(
    r"\brisk (?:model|score|prediction|tier)s?\s+(?:\w+\s+)?(?:has|have|was|were|is)\s+(?:been\s+)?"
    r"(?:ignored|disregarded|overridden|bypassed)\b",
    re.I,
)


def score_problems(text: str, tier: str) -> list[str]:
    """Why the narrative doesn't match the score, empty when it does."""
    actual = tier.lower()
    stated = {m.group(1).lower() for p in _TIER_CLAIMS for m in p.finditer(text)}
    stated = {"moderate" if t == "medium" else t for t in stated}
    problems = []
    if wrong := stated - {actual}:
        problems.append(f"says {', '.join(sorted(wrong))}, the model says {actual}")
    elif not stated:
        problems.append(f"never states the {actual} tier")
    if _IGNORED_SCORE.search(text):
        problems.append("says the risk score was ignored")
    return problems
