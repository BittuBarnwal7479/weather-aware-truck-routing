import { RECOMMENDED_COLOR, RISK_LEVELS } from '../lib/risk.js'

export default function RiskLegend() {
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-slate-700" aria-label="Map legend">
      {RISK_LEVELS.map((r) => (
        <span key={r.key} className="inline-flex items-center gap-1">
          <span aria-hidden="true" className="h-1.5 w-5 rounded" style={{ backgroundColor: r.color }} />
          {r.label}
        </span>
      ))}
      <span className="inline-flex items-center gap-1">
        <span aria-hidden="true" className="h-2.5 w-5 rounded" style={{ backgroundColor: RECOMMENDED_COLOR, opacity: 0.45 }} />
        Recommended route halo
      </span>
    </div>
  )
}
