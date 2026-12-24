"""Train the risk models on the Wisconsin property fund.

    models/xgboost/claim_probability.json  chance of a building or contents claim in a year
    models/xgboost/claim_severity.json     typical cost of that year's claims if there are any

Records go through the same entity summary and extract_features() as a PDF does.
One policyholder in five is held out, and the scores printed are for those.

Usage:
    python -m scripts.train_xgboost
"""

from pathlib import Path

import numpy as np
import xgboost as xgb
from scripts.property_fund import PolicyYear, load
from sklearn.metrics import brier_score_loss, roc_auc_score
from sklearn.model_selection import GroupKFold

from services.prediction.core.constants import FEATURE_NAMES
from services.prediction.services.feature_engineer import extract_features

OUTPUT_DIR = Path("models/xgboost")
SEED = 42

# More value or more past claims can't lower the risk, and a higher deductible can't raise it.
DIRECTIONS = {
    "insured_value": 1,
    "deductible": -1,
    "prior_claims_per_year": 1,
}
PARAMS = {
    "max_depth": 3,
    "learning_rate": 0.05,
    "subsample": 0.8,
    "colsample_bytree": 0.8,
    "min_child_weight": 20,
    "monotone_constraints": "(" + ",".join(str(DIRECTIONS[f]) for f in FEATURE_NAMES) + ")",
    "seed": SEED,
}
PROBABILITY = {**PARAMS, "objective": "binary:logistic"}
SEVERITY = {**PARAMS, "objective": "reg:quantileerror", "quantile_alpha": 0.5}
ROUNDS = 200
MASKED_COPIES = 3
MASK_SHARE = 0.4


def with_missing_facts(x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Add copies with facts blanked at random.

    The fund's records are complete but submissions often aren't. Without this,
    a submission that leaves out its deductible gets a badly skewed probability.
    """
    rng = np.random.default_rng(SEED)
    copies = np.repeat(x[None], MASKED_COPIES, axis=0).reshape(-1, x.shape[1])
    copies[rng.random(copies.shape) < MASK_SHARE] = np.nan
    return np.concatenate([x, copies]), np.tile(y, MASKED_COPIES + 1)


def fit(params: dict[str, object], x: np.ndarray, y: np.ndarray) -> xgb.Booster:
    x, y = with_missing_facts(x, y)
    return xgb.train(params, xgb.DMatrix(x, label=y, feature_names=FEATURE_NAMES), ROUNDS)


def predict(model: xgb.Booster, x: np.ndarray) -> np.ndarray:
    return model.predict(xgb.DMatrix(x, feature_names=FEATURE_NAMES))


def features(records: list[PolicyYear]) -> np.ndarray:
    return np.array([extract_features(r.entity_summary()) for r in records])


def cross_validate(records: list[PolicyYear]) -> list[float]:
    """AUC on five folds that never share a policyholder."""
    x = features(records)
    y = np.array([r.claims > 0 for r in records], dtype=float)
    groups = [r.policy for r in records]
    folds = GroupKFold(5, shuffle=True, random_state=SEED).split(x, groups=groups)
    return [
        roc_auc_score(y[te], predict(fit(PROBABILITY, x[tr], y[tr]), x[te])) for tr, te in folds
    ]


def main() -> None:
    records = load()
    train = [r for r in records if not r.held_out]
    test = [r for r in records if r.held_out]
    print(f"{len(train):,} policy years to train on, {len(test):,} held out")

    aucs = cross_validate(records)
    print(f"cross-validated AUC: {np.mean(aucs):.3f} ({min(aucs):.3f} to {max(aucs):.3f})")

    x_test = features(test)
    had_claim = np.array([r.claims > 0 for r in test], dtype=float)
    probability = fit(
        PROBABILITY, features(train), np.array([r.claims > 0 for r in train], dtype=float)
    )
    p = predict(probability, x_test)
    print(f"held-out AUC: {roc_auc_score(had_claim, p):.3f}")
    print(f"held-out Brier score: {brier_score_loss(had_claim, p):.3f}")

    # some claims closed without payment
    paid = [r for r in train if r.claim_cost > 0]
    severity = fit(SEVERITY, features(paid), np.array([r.claim_cost for r in paid]))
    paid_test = [r for r in test if r.claim_cost > 0]
    ratio = predict(severity, features(paid_test)) / np.array([r.claim_cost for r in paid_test])
    print(f"held-out claim cost within 3x: {np.mean((ratio > 1 / 3) & (ratio < 3)):.0%}")

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    probability.save_model(OUTPUT_DIR / "claim_probability.json")
    severity.save_model(OUTPUT_DIR / "claim_severity.json")
    print(f"saved to {OUTPUT_DIR}/")


if __name__ == "__main__":
    main()
