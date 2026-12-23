from pathlib import Path

import pytest

from services.ingestion.services.submission_fields import read_submission_fields
from services.ingestion.services.text_extractor import extract_all_pages


def test_reads_the_sample_submission() -> None:
    pages = extract_all_pages(Path("data/sample_submission.pdf").read_bytes())
    text = "\n\n".join(page_text for _, page_text in pages)

    fields = read_submission_fields(text)

    # liability and umbrella limits are not property values, and no deductible is given
    assert fields == {
        "INSURED_VALUE": ["$1,200,000", "$350,000"],
        "CLAIM_HISTORY": ["3 claims in 5 years, $144,500 total"],
    }


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Building Coverage: $2,000,000\nContents: $1.5 million", ["$2,000,000", "$1.5 million"]),
        ("Building limit\n$750k\n", ["$750k"]),
        ("Property: $900,000\nTotal Insured Value: $1,400,000", ["$1,400,000"]),
        ("The warehouse is insured for $1,200,000.", ["$1,200,000"]),
        ("General Liability: $2,000,000\nProperty Type: warehouse", None),
        ("Property damage: $87,000", None),
    ],
)
def test_insured_value(text: str, expected: list[str] | None) -> None:
    assert read_submission_fields(text).get("INSURED_VALUE") == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Deductible: $5,000", ["$5,000"]),
        ("Building Deductible (per occurrence): $10,000", ["$10,000"]),
        ("a $2,500 deductible applies", ["$2,500"]),
        ("Premium: $5,000", None),
    ],
)
def test_deductible(text: str, expected: list[str] | None) -> None:
    assert read_submission_fields(text).get("DEDUCTIBLE") == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Prior Claims: none", "0 claims in 5 years, $0 total"),
        ("Loss history (past 3 years): no losses", "0 claims in 3 years, $0 total"),
        ("No claims in five years.", "0 claims in 5 years, $0 total"),
        (
            "Claims History - last ten years\n2019: hail, $20k\n2021: theft\nBroker: 2020 Group $5",
            "2 claims in 10 years, $20,000 total",
        ),
        ("Prior Claims: fire, water damage", None),
        ("Founded in 2015 with revenue of $3,000,000", None),
    ],
)
def test_claim_history(text: str, expected: str | None) -> None:
    history = read_submission_fields(text).get("CLAIM_HISTORY")
    assert history == ([expected] if expected else None)
