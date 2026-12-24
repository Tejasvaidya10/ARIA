const CASES_MISSING = 'similar_cases_unavailable'
const SCORE_MISMATCH = 'llm_score_mismatch'
const UNSUPPORTED_AMOUNT = 'llm_unsupported_amount'
const REJECTIONS = [SCORE_MISMATCH, UNSUPPORTED_AMOUNT]

/** Which parts of an analysis are missing, from the reasons /synthesize gives. */
export function missingParts(data) {
  const reasons = data.degraded_reasons || []
  return {
    cases: reasons.includes(CASES_MISSING),
    narrativeRejected: reasons.some((r) => REJECTIONS.includes(r)),
    scoreMismatch: reasons.includes(SCORE_MISMATCH),
    unsupportedAmount: reasons.includes(UNSUPPORTED_AMOUNT),
    narrativeUnavailable: reasons.some((r) => r.startsWith('llm_') && !REJECTIONS.includes(r)),
  }
}
