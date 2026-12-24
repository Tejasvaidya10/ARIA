import DashboardLayout from '@/components/layout/DashboardLayout'
import EvalMetricCards from '@/components/eval/EvalMetricCards'
import EvalTierTable from '@/components/eval/EvalTierTable'
import evalReport from '@/data/eval-report.json'
import { formatMs } from '@/lib/formatters'

export default function EvalPage() {
  const { sample, tiers } = evalReport

  return (
    <DashboardLayout
      title="Risk Model Evaluation"
      subtitle={`${evalReport.held_out_policy_years.toLocaleString()} policy years from ${evalReport.held_out_policyholders} policyholders the model never saw`}
      view="eval"
      onViewChange={() => {}}
    >
      <div className="fade-in">
        <EvalMetricCards report={evalReport} />

        {/* Stats row */}
        <div className="grid grid-cols-3 gap-4 mb-6">
          <div className="card p-4 flex items-center justify-between">
            <span className="text-sm text-ink-500">Mean RAG Similarity</span>
            <span className="text-sm font-semibold font-mono brand-gradient-text">
              {(sample.mean_rag_similarity * 100).toFixed(1)}%
            </span>
          </div>
          <div className="card p-4 flex items-center justify-between">
            <span className="text-sm text-ink-500">Mean Processing Time</span>
            <span className="text-sm font-semibold font-mono brand-gradient-text">
              {formatMs(sample.mean_processing_time_ms)}
            </span>
          </div>
          <div className="card p-4 flex items-center justify-between">
            <span className="text-sm text-ink-500">Git Hash</span>
            <span className="text-sm font-mono text-ink-400">
              {evalReport.git_hash?.slice(0, 7) || 'N/A'}
            </span>
          </div>
        </div>

        <EvalTierTable tiers={tiers} />
      </div>
    </DashboardLayout>
  )
}
