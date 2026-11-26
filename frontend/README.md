# Frontend

React + Vite + Tailwind CSS + Mapbox GL JS. See the [project README](../README.md)
for setup, environment variables, tests and deployment.

```bash
npm ci
npm run dev        # http://localhost:5173 (proxies /api to Django on :8000)
npm test           # Vitest unit/component tests
npm run lint       # oxlint
npm run build      # production build in dist/
node scripts/e2e-smoke.mjs   # headless Chrome smoke test (both dev servers running)
```
