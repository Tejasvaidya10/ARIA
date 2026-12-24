"""Wording of the submission facts the risk model reads.

Ingestion writes these strings, training writes the same ones from the policy
records, and the prediction service reads them back into numbers.
"""

import re

INSURED_VALUE = "INSURED_VALUE"
DEDUCTIBLE = "DEDUCTIBLE"
CLAIM_HISTORY = "CLAIM_HISTORY"

_HISTORY = re.compile(r"(\d+) claims? in (\d+) years?")


def write_claim_history(claims: int, years: int, cost: float | None) -> str:
    claim_word = "claim" if claims == 1 else "claims"
    year_word = "year" if years == 1 else "years"
    total = "" if cost is None else f", ${cost:,.0f} total"
    return f"{claims} {claim_word} in {years} {year_word}{total}"


def read_claims_per_year(text: str) -> float | None:
    match = _HISTORY.search(text)
    if match is None or int(match[2]) == 0:
        return None
    return int(match[1]) / int(match[2])
