import { useEffect, useId, useMemo, useRef, useState } from 'react'

import { createPlaceSearch } from '../api/geocode.js'
import { formatLatLon, parseLatLon } from '../lib/coordinates.js'

// A location field. "lat, lon" can always be typed. Place search (Geocoding v6,
// temporary results, not stored) runs only when `token` is passed, which the
// app does only while the Mapbox map is loaded (ASSUMPTIONS.md #32).
// `searchHint` explains why search is off when `token` is null.
export default function LocationInput({ label, value, onChange, token, searchHint, error, disabled, fetchImpl }) {
  const id = useId()
  const [text, setText] = useState(value?.label ?? '')
  const [suggestions, setSuggestions] = useState([])
  const [searching, setSearching] = useState(false)
  const [searchError, setSearchError] = useState(null)
  const searchRef = useRef(null)

  const search = useMemo(() => {
    if (!token) return null
    return createPlaceSearch({
      token,
      fetchImpl,
      onResults: (results) => {
        setSearchError(null)
        setSuggestions(results)
      },
      onError: (e) => {
        setSuggestions([])
        setSearchError(e.message)
      },
      onLoading: setSearching,
    })
  }, [token, fetchImpl])

  useEffect(() => {
    searchRef.current = search
    return () => search?.cancel()
  }, [search])

  function handleText(next) {
    setText(next)
    setSearchError(null)
    const coordinate = parseLatLon(next)
    if (coordinate) {
      searchRef.current?.cancel()
      setSuggestions([])
      onChange({ ...coordinate, label: formatLatLon(coordinate) })
      return
    }
    onChange(null)
    searchRef.current?.search(next)
  }

  function choose(place) {
    searchRef.current?.cancel()
    setSuggestions([])
    setText(place.label)
    onChange({ lat: place.lat, lon: place.lon, label: place.label })
  }

  // Suggestions are only shown while search is enabled (they vanish if the map fails).
  const visibleSuggestions = token ? suggestions : []
  const hint = token
    ? 'Search for a place, or enter coordinates as "lat, lon".'
    : `Enter coordinates as "lat, lon". ${searchHint ?? 'Place search needs VITE_MAPBOX_TOKEN.'}`
  const listId = `${id}-suggestions`

  return (
    <div className="relative">
      <label htmlFor={id} className="block text-sm font-medium text-slate-700">
        {label}
      </label>
      <input
        id={id}
        type="text"
        autoComplete="off"
        value={text}
        disabled={disabled}
        onChange={(e) => handleText(e.target.value)}
        aria-invalid={Boolean(error)}
        aria-describedby={`${id}-hint`}
        aria-controls={visibleSuggestions.length ? listId : undefined}
        aria-expanded={visibleSuggestions.length > 0}
        role="combobox"
        aria-autocomplete="list"
        placeholder={token ? 'City, address or lat, lon' : 'e.g. 41.8781, -87.6298'}
        className={`mt-1 block w-full rounded-md border px-3 py-2 text-sm shadow-sm focus:outline-none focus:ring-2 focus:ring-blue-500 disabled:bg-slate-100 ${
          error ? 'border-red-500' : 'border-slate-300'
        }`}
      />
      <p id={`${id}-hint`} className="mt-1 text-xs text-slate-500">
        {value ? (
          <span className="text-emerald-700">Selected: {formatLatLon(value)}</span>
        ) : searching ? (
          'Searching…'
        ) : (
          hint
        )}
      </p>
      {token && searchError && <p className="mt-1 text-xs text-amber-700">{searchError}</p>}
      {error && <p className="mt-1 text-xs text-red-600">{error}</p>}
      {visibleSuggestions.length > 0 && (
        <ul
          id={listId}
          role="listbox"
          className="absolute z-20 mt-1 max-h-60 w-full overflow-auto rounded-md border border-slate-200 bg-white text-sm shadow-lg"
        >
          {visibleSuggestions.map((place) => (
            <li key={place.id} role="option" aria-selected="false">
              <button
                type="button"
                onClick={() => choose(place)}
                className="block w-full px-3 py-2 text-left hover:bg-blue-50 focus:bg-blue-50 focus:outline-none"
              >
                {place.label}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
