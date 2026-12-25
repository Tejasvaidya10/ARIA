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
        ("TIV: $96,000,000\nM. Jones, broker", ["$96,000,000"]),
        ("Insured value: $500,000\nK Street school", ["$500,000"]),
        ("The school is insured for $1.5\nmillion.", ["$1.5\nmillion"]),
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
        ("Total insured value: $96,000,000\nDeductible: $2,500", ["$2,500"]),
        ("Contents: $350,000\nDeductible\n$5,000", ["$5,000"]),
        ("Insured value: $96,000,000   Deductible: $2,500", ["$2,500"]),
        ("Total insured value: $96,000,000\nDeductible: none", None),
        ("Total insured value: $96,000,000\nDeductible applies per claim", None),
        ("The policy carries a $2,500\ndeductible for all perils.", ["$2,500"]),
        ("a $2,500 deductible\n$96,000,000 limit", ["$2,500"]),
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
        (
            "Claim history\n3 claims in 5 years\nLargest loss $87,000\nTotal paid $144,500",
            "3 claims in 5 years, $144,500 total",
        ),
        ("Claim history\n3 claims in 5 years, $9,000\ntotal", "3 claims in 5 years, $9,000 total"),
        ("Prior Claims: fire, water damage", None),
        ("Founded in 2015 with revenue of $3,000,000", None),
    ],
)
def test_claim_history(text: str, expected: str | None) -> None:
    history = read_submission_fields(text).get("CLAIM_HISTORY")
    assert history == ([expected] if expected else None)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "Total insured value: $48,500,000. Deductible: $10,000.\nClaim history: 5 claims in 5 "
            "years, $212,000 total. Causes were water damage in March 2022, hail\ndamage in June "
            "2023 and vandalism in October 2024.",
            ("$48,500,000", "$10,000", "5 claims in 5 years, $212,000 total"),
        ),
        (
            "Buildings: village hall and a garage built in 1987. Sum insured: $6,200,000\nwith a "
            "deductible of $1,000.\nClaim history: 1 claim in 4 years, $4,300 total, for lightning.",
            ("$6,200,000", "$1,000", "1 claim in 4 years, $4,300 total"),
        ),
        (
            "Building insured value: $3,400,000. Deductible: $5,000.\nClaim history: 2 claims in 5 "
            "years, $61,500 total. A kitchen fire on May 3, 2021 and hail damage on April\n19, "
            "2024, both handled by State Farm.",
            ("$3,400,000", "$5,000", "2 claims in 5 years, $61,500 total"),
        ),
        (
            "wants commercial property cover for an office building at 900 Harbor Drive. Insured "
            "value: $22,000,000. Deductible:\n$25,000.",
            ("$22,000,000", "$25,000", None),
        ),
    ],
    ids=["school", "village", "motel", "office"],
)
def test_facts_written_as_sentences(text: str, expected: tuple[str | None, ...]) -> None:
    fields = read_submission_fields(text)
    found = [fields.get(k) for k in ("INSURED_VALUE", "DEDUCTIBLE", "CLAIM_HISTORY")]
    assert found == [[value] if value else None for value in expected]


@pytest.mark.parametrize(
    "text",
    [
        "Limit of insurance: $1,000,000 per occurrence, $2,000,000 aggregate",
        "Public Liability\nSum insured: $10,000,000",
        "Fleet insured value: $420,000",
        "The van is insured for $30,000.",
        "Expiring insured value: $5,000,000",
        "Insured value (2024): $5,000,000\nInsured value (2025): $6,000,000",
        "Insured value   Deductible\n$3,000,000   $10,000",
        "Total paid losses: $212,000",
        "The insured loss was $350,000",
    ],
)
def test_other_amounts_are_not_read_as_insured_value_or_deductible(text: str) -> None:
    fields = read_submission_fields(text)
    assert "INSURED_VALUE" not in fields
    assert "DEDUCTIBLE" not in fields


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("They had four losses over the past six years.", "4 claims in 6 years"),
        ("In the past ten years they filed only one claim.", "1 claim in 10 years"),
        ("Claim history (3 years): 2 claims", "2 claims in 3 years"),
        (
            "Claim history: 2 claims in 5 years\n2021: fire, $9k\n2024: hail, $1k",
            "2 claims in 5 years, $10,000 total",
        ),
        ("Our agency handled 24 claims in 5 years.", None),
        ("Auto claim history: 4 claims in 3 years", None),
        ("Claim history: 1 claim since 2022", None),
        ("1 claim in 3 years. 6 claims in 10 years.", None),
        ("No open claims at present.", None),
    ],
)
def test_claim_counts_in_prose(text: str, expected: str | None) -> None:
    history = read_submission_fields(text).get("CLAIM_HISTORY")
    assert history == ([expected] if expected else None)
