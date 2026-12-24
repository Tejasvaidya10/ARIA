import numpy as np
import pytest

from services.prediction.core.constants import FEATURE_DISPLAY_NAMES, FEATURE_NAMES
from services.prediction.services.feature_engineer import (
    _parse_money,
    extract_features,
)
from services.shared.submission import write_claim_history


def test_reads_each_fact(sample_entity_summary: dict[str, list[str]]) -> None:
    features = dict(zip(FEATURE_NAMES, extract_features(sample_entity_summary), strict=True))
    assert features == pytest.approx(
        {"insured_value": 1.55, "deductible": 0.005, "prior_claims_per_year": 0.6}
    )


def test_facts_left_out_are_missing_not_zero() -> None:
    assert np.isnan(extract_features({})).all()
    assert np.isnan(extract_features({"MONEY": ["$50,000"], "PERIL": ["fire"]})).all()


@pytest.mark.parametrize(("claims", "years", "rate"), [(0, 5, 0.0), (1, 1, 1.0), (12, 4, 3.0)])
def test_claim_history_wording_round_trips(claims: int, years: int, rate: float) -> None:
    text = write_claim_history(claims, years, 1_234_567)
    features = dict(zip(FEATURE_NAMES, extract_features({"CLAIM_HISTORY": [text]}), strict=True))
    assert features["prior_claims_per_year"] == rate


def test_every_feature_has_a_display_name() -> None:
    assert list(FEATURE_DISPLAY_NAMES) == FEATURE_NAMES


def test_monetary_parsing() -> None:
    assert _parse_money("$50,000") == pytest.approx(0.05)
    assert _parse_money("$1.5 million") == pytest.approx(1.5)
    assert _parse_money("$2 billion") == pytest.approx(2000.0)
    assert _parse_money("not a number") is None


def test_monetary_parsing_shorthand() -> None:
    assert _parse_money("$50k") == pytest.approx(0.05)
    assert _parse_money("approx $50k") == pytest.approx(0.05)
    assert _parse_money("2M") == pytest.approx(2.0)
    assert _parse_money("$1.5M") == pytest.approx(1.5)
