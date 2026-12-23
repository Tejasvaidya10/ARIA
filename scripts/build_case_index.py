"""Build the FAISS index of past cases from the Wisconsin property fund.

One case per policyholder: its latest policy year, described as it looked
beforehand, and what happened that year. Policyholders held out from training
are left out here too, so evaluation never retrieves its own answers.

Usage:
    python -m scripts.build_case_index
"""

from pathlib import Path

from scripts.property_fund import PolicyYear, load

from services.rag.core.schemas import CaseRecord
from services.rag.services.embedder import embed_batch, entities_to_text, load_embedding_model
from services.rag.services.index_manager import FAISSIndexManager

INDEX_PATH = "data/faiss/case_index.faiss"
STORE_PATH = "data/faiss/case_store.json"


def to_case(case_id: int, record: PolicyYear) -> CaseRecord:
    facts = [
        f"insured value ${record.insured_value:,.0f}",
        f"deductible ${record.deductible:,.0f}",
    ]
    if history := record.entity_summary().get("CLAIM_HISTORY"):
        facts.append(f"{history[0]} beforehand")

    if record.claims:
        noun = "claim" if record.claims == 1 else "claims"
        outcome = f"{record.claims} {noun} in {record.year}, ${record.claim_cost:,.0f} paid"
    else:
        outcome = f"no claims in {record.year}"

    return CaseRecord(
        case_id=case_id,
        policy_id=record.policy,
        summary=f"local government property, {', '.join(facts)}",
        outcome=outcome,
        risk_tier="INFO",
        claim_amount=record.claim_cost,
    )


def main() -> None:
    latest = {r.policy: r for r in load() if not r.held_out}
    records = list(latest.values())
    cases = [to_case(i, r) for i, r in enumerate(records)]

    print(f"embedding {len(cases)} cases...")
    model = load_embedding_model("all-MiniLM-L6-v2")
    vectors = embed_batch(model, [entities_to_text(r.entity_summary()) for r in records])

    Path(INDEX_PATH).parent.mkdir(parents=True, exist_ok=True)
    manager = FAISSIndexManager(dimension=vectors.shape[1])
    manager.add(vectors, cases)
    manager.save(INDEX_PATH, STORE_PATH)
    print(f"{manager.total_indexed} cases in {INDEX_PATH}")


if __name__ == "__main__":
    main()
