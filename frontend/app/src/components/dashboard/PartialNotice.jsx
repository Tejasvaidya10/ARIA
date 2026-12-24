import { missingParts } from '@/lib/partial'

export default function PartialNotice({ data }) {
  if (!data.degraded) return null

  const missing = missingParts(data)
  const messages = []
  if (missing.narrativeUnavailable) {
    messages.push("The language model didn't return a usable answer, so the narrative is a standard summary of the risk score.")
  }
  if (missing.scoreMismatch) {
    messages.push("The written narrative didn't clearly match the risk score, so a standard summary replaced it.")
  }
  if (missing.unsupportedAmount) {
    messages.push("The written narrative gave a dollar amount that doesn't match the document, the score or the similar cases, so a standard summary replaced it.")
  }
  if (missing.cases) {
    messages.push("Similar past cases couldn't be retrieved.")
  }
  if (messages.length === 0) {
    messages.push('Part of this analysis is missing.')
  }

  return (
    <div role="status" className="mb-6 p-4 bg-amber-50 border border-amber-200 rounded-lg text-amber-800 text-sm">
      <p className="font-semibold">Partial analysis</p>
      {messages.map((message) => (
        <p key={message} className="mt-1">{message}</p>
      ))}
      <p className="mt-1">This doesn't change the risk score. Review this submission before making a decision.</p>
    </div>
  )
}
