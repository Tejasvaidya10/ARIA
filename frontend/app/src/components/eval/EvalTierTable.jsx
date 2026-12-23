import RiskBadge from '@/components/shared/RiskBadge'

const HEADINGS = ['Tier', 'Policies', 'Predicted to claim', 'Really had a claim']

export default function EvalTierTable({ tiers }) {
  return (
    <div className="card overflow-hidden">
      <div className="px-5 py-4 border-b border-surface-200">
        <h3 className="text-sm font-semibold text-ink-900">What Happened in Each Tier</h3>
        <p className="text-[11px] text-ink-400">Share of policies with a building or contents claim that year</p>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="bg-surface-50 text-left">
              {HEADINGS.map((heading) => (
                <th key={heading} className="px-4 py-3 text-[10px] font-semibold text-ink-400 uppercase tracking-wider">
                  {heading}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-surface-200">
            {tiers.map((t) => (
              <tr key={t.tier}>
                <td className="px-4 py-3"><RiskBadge tier={t.tier} size="sm" /></td>
                <td className="px-4 py-3 font-mono text-xs text-ink-600">{t.policies}</td>
                <td className="px-4 py-3 font-mono text-xs text-ink-600">{(t.predicted_claim_rate * 100).toFixed(0)}%</td>
                <td className="px-4 py-3 font-mono text-xs text-ink-900 font-semibold">{(t.actual_claim_rate * 100).toFixed(0)}%</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
