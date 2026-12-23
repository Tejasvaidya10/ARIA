from services.llm.core.schemas import PredictionOutput, SearchOutput


def template_narrative(prediction: PredictionOutput, search: SearchOutput | None) -> str:
    """Plain narrative built only from the scorer's output, for when the LLM can't write one."""
    lines = [
        "## Risk summary",
        "",
        "The written analysis is unavailable, so this summary was filled in directly from "
        "the risk model. An underwriter should review it before any decision.",
        "",
        f"- Risk tier: {prediction.risk_tier}",
        f"- Claim probability: {prediction.risk_probability:.0%}",
        f"- Predicted claim amount: ${prediction.predicted_claim_amount:,.0f}",
        f"- Model confidence: {prediction.confidence_score:.0%}",
        "",
        "## Main risk factors",
        "",
    ]
    for factor in prediction.key_risk_factors:
        effect = "raises" if factor.direction == "increases_risk" else "lowers"
        lines.append(f"- {factor.name} {effect} the risk (SHAP {factor.shap_value:+.2f})")
    if not prediction.key_risk_factors:
        lines.append("- The model reported no individual factors.")

    lines += ["", "## Similar cases", ""]
    if search is None:
        lines.append("Historical cases could not be retrieved.")
    elif not search.results:
        lines.append("No similar historical cases were found.")
    else:
        for case in search.results:
            outcome = f", outcome: {case.outcome}" if case.outcome else ""
            lines.append(f"- {case.policy_id} (similarity {case.similarity_score:.2f}){outcome}")
    return "\n".join(lines)
