import { missingParts } from '@/lib/partial'
import KpiCards from './KpiCards'
import ShapFactors from './ShapFactors'
import EntitiesCard from './EntitiesCard'
import MissingFactsNotice from './MissingFactsNotice'
import NarrativeCard from './NarrativeCard'
import SimilarCases from './SimilarCases'
import PartialNotice from './PartialNotice'
import PipelineTrace from './PipelineTrace'

export default function AnalysisView({ data }) {
  const missing = missingParts(data)

  return (
    <div className="fade-in">
      <PartialNotice data={data} />
      <MissingFactsNotice entities={data.entities} />
      <KpiCards data={data} />

      <div className="grid grid-cols-3 gap-5">
        {/* Left column: SHAP + Entities */}
        <div className="col-span-1 space-y-5">
          <ShapFactors factors={data.key_risk_factors} />
          <EntitiesCard entities={data.entities} />
        </div>

        {/* Center column: Narrative */}
        <div className="col-span-1">
          <NarrativeCard
            narrative={data.underwriter_narrative}
            standardSummary={missing.narrativeUnavailable || missing.narrativeRejected}
          />
        </div>

        {/* Right column: Similar Cases + Pipeline */}
        <div className="col-span-1 space-y-5">
          <SimilarCases cases={data.similar_cases} unavailable={missing.cases} />
          <PipelineTrace trace={data.pipeline_trace} />
        </div>
      </div>
    </div>
  )
}
