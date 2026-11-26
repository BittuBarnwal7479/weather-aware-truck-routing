// DEVELOPMENT FIXTURE loader. Only reachable when import.meta.env.DEV is true,
// so production builds never include the fixture.
//
// The fixture is SYNTHETIC: made-up routes and made-up weather run through the
// real backend pipeline by backend/scripts/generate_dev_fixture.py. It is for
// UI development when live credentials are unavailable, never a real result.

export async function loadDevFixture() {
  const module = await import('./devFixtureResponse.json')
  return structuredClone(module.default)
}

// Matching synthetic corridor heatmap (same made-up storm), dev builds only.
export async function loadDevHeatmapFixture() {
  const module = await import('./devHeatmapFixture.json')
  return structuredClone(module.default)
}
