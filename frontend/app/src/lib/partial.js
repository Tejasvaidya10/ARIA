const CASES_MISSING = 'similar_cases_unavailable'
const NARRATIVE_REJECTED = 'llm_score_mismatch'

/** Which parts of an analysis are missing, from the reasons /synthesize gives. */
export function missingParts(data) {
  const reasons = data.degraded_reasons || []
  return {
    cases: reasons.includes(CASES_MISSING),
    narrativeRejected: reasons.includes(NARRATIVE_REJECTED),
    narrativeUnavailable: reasons.some((r) => r.startsWith('llm_') && r !== NARRATIVE_REJECTED),
  }
}
