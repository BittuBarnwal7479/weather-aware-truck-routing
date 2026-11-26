// Explains, in words, the ranking the backend already decided.
//
// - Never re-ranks: the API order (rank 1, 2, ...) is authoritative.
// - Compares the recommended route with the runner-up on the official criteria,
//   in order, using `summary.full_precision` (exact decimal strings).
// - Rounded values are used only to format the sentence.

import { compareDecimal } from './decimal.js'

const CRITERIA = [
  { key: 'severe_miles', name: 'Severe miles', better: 'fewer Severe miles' },
  { key: 'high_miles', name: 'High miles', better: 'fewer High miles' },
  { key: 'average_risk', name: 'average risk', better: 'a lower average risk' },
  { key: 'travel_time_seconds', name: 'travel time', better: 'a shorter travel time' },
]

// Display text for a criterion, from the rounded API values.
function display(criterion, summary) {
  const v = summary[criterion.key]
  if (criterion.key === 'travel_time_seconds') return `${Math.round(v / 60)} min`
  if (criterion.key === 'average_risk') return Number(v).toFixed(3)
  return `${v} mi`
}

// Shows the exact digits when the rounded values look identical.
function displayPair(criterion, a, b) {
  const shownA = display(criterion, a.summary)
  const shownB = display(criterion, b.summary)
  if (shownA !== shownB) return `${shownA} vs ${shownB}`
  const exactA = a.summary.full_precision[criterion.key]
  const exactB = b.summary.full_precision[criterion.key]
  return `${shownA} vs ${shownB} when rounded; exactly ${exactA} vs ${exactB}`
}

export function explainRecommendation(response) {
  const { routes } = response

  if (response.no_safe_route_available) {
    return {
      kind: 'no_safe_route',
      title: response.message ?? 'No safe route available',
      detail:
        'Every returned route has at least one stretch classified No Travel. ' +
        'Routes are still listed in ranking order so they can be compared, but none is recommended.',
    }
  }

  const recommended = routes.find((r) => r.recommended)
  if (!recommended) {
    return { kind: 'none', title: 'No recommendation', detail: 'The server did not mark a recommended route.' }
  }

  if (routes.length === 1) {
    return {
      kind: 'only_route',
      title: `${recommended.route_id} is the only route returned`,
      detail: 'Mapbox returned a single route, so there were no alternatives to compare.',
    }
  }

  const runnerUp = routes.find((r) => r.rank === recommended.rank + 1)
  const title = `${recommended.route_id} is recommended`

  if (!recommended.has_no_travel && runnerUp.has_no_travel) {
    return {
      kind: 'safeguard',
      title,
      detail:
        `${runnerUp.route_id} includes No Travel conditions. Routes without No Travel miles are ranked ` +
        'ahead of routes with them. This safety safeguard is an engineering decision, not an assessment rule.',
    }
  }

  const tied = []
  for (const criterion of CRITERIA) {
    const order = compareDecimal(
      recommended.summary.full_precision[criterion.key],
      runnerUp.summary.full_precision[criterion.key],
    )
    if (order < 0) {
      const prefix = tied.length ? `Tied with ${runnerUp.route_id} on ${tied.join(', ')}; it has` : 'It has'
      return {
        kind: criterion.key,
        title,
        detail: `${prefix} ${criterion.better} than ${runnerUp.route_id} (${displayPair(criterion, recommended, runnerUp)}).`,
      }
    }
    if (order > 0) {
      // Cannot happen if the API ranked correctly; say so rather than guess.
      return {
        kind: 'inconsistent',
        title,
        detail: `The server ranked ${recommended.route_id} first, but the values received do not explain why.`,
      }
    }
    tied.push(criterion.name)
  }

  return {
    kind: 'full_tie',
    title,
    detail:
      `It is exactly tied with ${runnerUp.route_id} on every ranking criterion. ` +
      "Tied routes keep Mapbox's original order.",
  }
}
