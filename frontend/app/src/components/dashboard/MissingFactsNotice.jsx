const KEY_FACTS = [
  { label: 'INSURED_VALUE', name: 'insured value' },
  { label: 'DEDUCTIBLE', name: 'deductible' },
  { label: 'CLAIM_HISTORY', name: 'claim history' },
]

export default function MissingFactsNotice({ entities }) {
  const missing = KEY_FACTS.filter(({ label }) => !entities?.[label]?.length).map(({ name }) => name)
  if (missing.length === 0) return null

  return (
    <div role="status" className="mb-6 p-4 bg-amber-50 border border-amber-200 rounded-lg text-amber-800 text-sm">
      <p className="font-semibold">Not found in the document: {missing.join(', ')}</p>
      <p className="mt-1">
        The risk score was calculated without {missing.length === 1 ? 'this' : 'these'}. If the document does state{' '}
        {missing.length === 1 ? 'it' : 'them'}, the score may be off.
      </p>
    </div>
  )
}
