FEATURE_NAMES = [
    "insured_value",
    "deductible",
    "prior_claims_per_year",
]

FEATURE_DISPLAY_NAMES: dict[str, str] = {
    "insured_value": "Insured value",
    "deductible": "Deductible",
    "prior_claims_per_year": "Prior claims per year",
}

TOP_K_SHAP_FEATURES = 5
