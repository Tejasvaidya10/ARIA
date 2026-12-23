const formatPct = (value) => `${(value * 100).toFixed(0)}%`

export default function EvalMetricCards({ report }) {
  const { model, sample } = report
  const cards = [
    {
      label: 'Held-out AUC',
      value: model.auc.toFixed(2),
      desc: 'Chance a policy with a claim scores above one without. 0.5 is a coin flip.',
    },
    {
      label: 'Cross-validated AUC',
      value: model.cross_validated_auc.toFixed(2),
      desc: 'Average of five splits that never share a policyholder',
    },
    {
      label: 'Claim cost within 3x',
      value: formatPct(model.claim_cost_within_3x),
      desc: 'Predicted cost against what was paid. Claim sizes are hard to predict.',
    },
    {
      label: 'Pipeline checks',
      value: `${sample.consistency_passed}/${sample.cases}`,
      desc: 'Sampled policies that score the same when run twice',
    },
  ]

  return (
    <div className="grid grid-cols-4 gap-4 mb-6">
      {cards.map(({ label, value, desc }) => (
        <div key={label} className="card p-5">
          <p className="text-[10px] font-semibold text-ink-400 uppercase tracking-wider mb-3">{label}</p>
          <p className="text-3xl font-bold text-ink-900">{value}</p>
          <p className="text-[11px] text-ink-400 mt-1">{desc}</p>
        </div>
      ))}
    </div>
  )
}
