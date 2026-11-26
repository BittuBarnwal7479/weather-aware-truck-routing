import { riskColor } from '../lib/risk.js'

export default function RiskBadge({ level, label }) {
  return (
    <span className="inline-flex items-center gap-1.5 rounded-full bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-800">
      <span aria-hidden="true" className="h-2.5 w-2.5 rounded-full" style={{ backgroundColor: riskColor(level) }} />
      {label}
    </span>
  )
}
