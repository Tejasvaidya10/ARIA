import pytest


@pytest.fixture()
def sample_entity_summary() -> dict[str, list[str]]:
    return {
        "PERIL": ["fire", "flood"],
        "COVERAGE_TYPE": ["general liability", "property"],
        "PROPERTY_TYPE": ["warehouse"],
        "MONEY": ["$1,000,000", "$500,000"],
        "CLAIM_STATUS": ["open"],
    }


@pytest.fixture()
def empty_entity_summary() -> dict[str, list[str]]:
    return {}


@pytest.fixture()
def uploaded_entity_summary() -> dict[str, list[str]]:
    """What /extract returns for data/sample_submission.pdf."""
    return {
        "ORG": [
            "Commercial Property Insurance Submission\nPolicyholder",
            "Acme Warehouse Corp.",
            "TX",
            "FEMA Zone AE",
            "National Mutual Insurance Co.",
        ],
        "POLICY_NUMBER": ["PLY-2025-00312"],
        "CARDINAL": ["450", "3", "2", "42"],
        "GPE": ["Houston"],
        "MONEY": [
            "2,000,000",
            "1,200,000",
            "350,000",
            "3,000,000",
            "87,000",
            "12,500",
            "45,000",
            "8,500,000",
        ],
        "PROPERTY_TYPE": ["frame construction"],
        "LOC": ["Gulf Coast"],
        "PERIL": ["hurricane", "fire", "theft"],
        "TIME": ["24-hour"],
        "PERSON": ["Claim History"],
        "DATE": ["Last 5 Years", "Annual", "2022", "2024", "March 2025"],
        "PERCENT": ["35%"],
        "INSURED_VALUE": ["$1,200,000", "$350,000"],
        "CLAIM_HISTORY": ["3 claims in 5 years, $144,500 total"],
    }
