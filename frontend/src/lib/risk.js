// Risk levels as returned by the API (`risk_level`), lowest to highest.
export const RISK_LEVELS = [
  { key: 'low', label: 'Low', color: '#16a34a' },
  { key: 'moderate', label: 'Moderate', color: '#eab308' },
  { key: 'high', label: 'High', color: '#f97316' },
  { key: 'severe', label: 'Severe', color: '#dc2626' },
  { key: 'no_travel', label: 'No Travel', color: '#6b21a8' },
]

export const UNKNOWN_RISK_COLOR = '#64748b'

export function riskColor(level) {
  return RISK_LEVELS.find((r) => r.key === level)?.color ?? UNKNOWN_RISK_COLOR
}

export const RECOMMENDED_COLOR = '#2563eb'
