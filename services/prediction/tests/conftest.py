import pytest


@pytest.fixture
def sample_entity_summary() -> dict[str, list[str]]:
    return {
        "PERIL": ["fire", "water damage"],
        "PROPERTY_TYPE": ["masonry commercial"],
        "INSURED_VALUE": ["$1,200,000", "$350,000"],
        "DEDUCTIBLE": ["$5,000"],
        "CLAIM_HISTORY": ["3 claims in 5 years, $144,500 total"],
    }
