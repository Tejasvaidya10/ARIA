import re

import numpy as np

from services.prediction.core.constants import FEATURE_NAMES
from services.shared.submission import (
    CLAIM_HISTORY,
    DEDUCTIBLE,
    INSURED_VALUE,
    read_claims_per_year,
)


def extract_features(entity_summary: dict[str, list[str]]) -> np.ndarray:  # type: ignore[type-arg]
    """Turn an entity summary into the risk model's inputs.

    A fact the submission doesn't state is NaN, which XGBoost treats as missing.
    Money is in millions of dollars.
    """
    values = _amounts(entity_summary.get(INSURED_VALUE, []))
    deductibles = _amounts(entity_summary.get(DEDUCTIBLE, []))
    histories = [read_claims_per_year(text) for text in entity_summary.get(CLAIM_HISTORY, [])]
    claims_per_year = next((h for h in histories if h is not None), np.nan)

    features = {
        "insured_value": sum(values) if values else np.nan,
        "deductible": deductibles[0] if deductibles else np.nan,
        "prior_claims_per_year": claims_per_year,
    }
    return np.array([features[name] for name in FEATURE_NAMES], dtype=np.float64)


def _amounts(texts: list[str]) -> list[float]:
    return [amount for text in texts if (amount := _parse_money(text)) is not None]


def _parse_money(text: str) -> float | None:
    """Parse a money string into millions. Returns None if unparseable."""
    for symbol in ("$", "£", "€", "¥"):
        text = text.replace(symbol, "")
    cleaned = text.replace(",", "").strip().lower()

    multiplier = 1e-6  # raw dollars → millions

    if "billion" in cleaned:
        multiplier = 1_000.0
        cleaned = cleaned.replace("billion", "").strip()
    elif "million" in cleaned:
        multiplier = 1.0
        cleaned = cleaned.replace("million", "").strip()
    elif re.search(r"\d\s*m\b", cleaned):
        multiplier = 1.0
        cleaned = re.sub(r"m\b", "", cleaned).strip()
    elif re.search(r"\d\s*k\b", cleaned):
        multiplier = 1e-3
        cleaned = re.sub(r"k\b", "", cleaned).strip()

    match = re.search(r"[\d.]+", cleaned)
    if not match:
        return None

    try:
        return float(match.group()) * multiplier
    except ValueError:
        return None
