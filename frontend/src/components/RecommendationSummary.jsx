import { explainRecommendation } from '../lib/explain.js'

export default function RecommendationSummary({ response }) {
  const explanation = explainRecommendation(response)
  const danger = explanation.kind === 'no_safe_route'
  return (
    <section
      role={danger ? 'alert' : 'status'}
      className={`rounded-lg border p-4 ${danger ? 'border-purple-300 bg-purple-50' : 'border-blue-200 bg-blue-50'}`}
    >
      <h2 className={`font-semibold ${danger ? 'text-purple-900' : 'text-blue-900'}`}>{explanation.title}</h2>
      <p className={`mt-1 text-sm ${danger ? 'text-purple-900' : 'text-blue-900'}`}>{explanation.detail}</p>
      <p className="mt-2 text-xs text-slate-600">
        Ranking: fewest Severe miles, then fewest High miles, then lowest average risk, then shortest travel time.
      </p>
    </section>
  )
}
