// Public Mapbox token for the browser (map tiles + place search).
// Only a public `pk.*` token is accepted. The backend's MAPBOX_TOKEN is never
// exposed: Vite only bundles variables prefixed with VITE_.
export function readPublicToken(raw) {
  const token = (raw ?? '').trim()
  if (!token) return null
  if (!token.startsWith('pk.')) {
    console.error('VITE_MAPBOX_TOKEN must be a public pk.* token; ignoring it.')
    return null
  }
  return token
}

export const MAPBOX_PUBLIC_TOKEN = readPublicToken(import.meta.env.VITE_MAPBOX_TOKEN)
