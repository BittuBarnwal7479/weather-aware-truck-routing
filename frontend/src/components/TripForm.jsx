import { useState } from 'react'

import { defaultDepartureValue, localInputToIso } from '../lib/departure.js'
import { validateTrip } from '../lib/tripValidation.js'
import LocationInput from './LocationInput.jsx'

const INTERVALS = [10, 25, 50]

export default function TripForm({ onSubmit, loading, serverErrors = {}, token, searchHint, fetchImpl }) {
  const [origin, setOrigin] = useState(null)
  const [destination, setDestination] = useState(null)
  const [departure, setDeparture] = useState(() => defaultDepartureValue())
  const [load, setLoad] = useState('')
  const [interval, setIntervalMiles] = useState(25)
  const [clientErrors, setClientErrors] = useState({})

  const errors = { ...serverErrors, ...clientErrors }

  function handleSubmit(event) {
    event.preventDefault()
    const found = validateTrip({ origin, destination, departure, load })
    setClientErrors(found)
    if (Object.keys(found).length) return
    onSubmit({
      origin: { lat: origin.lat, lon: origin.lon },
      destination: { lat: destination.lat, lon: destination.lon },
      departure_time: localInputToIso(departure),
      load_lb: Number(load),
      checkpoint_interval_miles: interval,
    })
  }

  const inputClass = (field) =>
    `mt-1 block w-full rounded-md border px-3 py-2 text-sm shadow-sm focus:outline-none focus:ring-2 focus:ring-blue-500 disabled:bg-slate-100 ${
      errors[field] ? 'border-red-500' : 'border-slate-300'
    }`

  return (
    <form onSubmit={handleSubmit} noValidate className="space-y-4" aria-label="Trip details">
      <LocationInput label="Origin" value={origin} onChange={setOrigin} token={token} searchHint={searchHint}
        error={errors.origin} disabled={loading} fetchImpl={fetchImpl} />
      <LocationInput label="Destination" value={destination} onChange={setDestination} token={token} searchHint={searchHint}
        error={errors.destination} disabled={loading} fetchImpl={fetchImpl} />

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <div>
          <label htmlFor="departure" className="block text-sm font-medium text-slate-700">
            Departure (your local time)
          </label>
          <input id="departure" type="datetime-local" value={departure} disabled={loading}
            onChange={(e) => setDeparture(e.target.value)} className={inputClass('departure_time')}
            aria-invalid={Boolean(errors.departure_time)} />
          {errors.departure_time && <p className="mt-1 text-xs text-red-600">{errors.departure_time}</p>}
        </div>
        <div>
          <label htmlFor="load" className="block text-sm font-medium text-slate-700">
            Load weight (lb)
          </label>
          <input id="load" type="number" inputMode="decimal" min="0" step="any" value={load}
            disabled={loading} placeholder="e.g. 35000" onChange={(e) => setLoad(e.target.value)}
            className={inputClass('load_lb')} aria-invalid={Boolean(errors.load_lb)} />
          {errors.load_lb && <p className="mt-1 text-xs text-red-600">{errors.load_lb}</p>}
        </div>
      </div>

      <fieldset>
        <legend className="block text-sm font-medium text-slate-700">Weather checkpoint every</legend>
        <div className="mt-1 inline-flex rounded-md shadow-sm" role="radiogroup">
          {INTERVALS.map((miles, i) => (
            <label key={miles} className={`cursor-pointer border px-4 py-2 text-sm ${
              i === 0 ? 'rounded-l-md' : ''} ${i === INTERVALS.length - 1 ? 'rounded-r-md' : '-ml-px'} ${
              interval === miles ? 'z-10 border-blue-600 bg-blue-600 text-white' : 'border-slate-300 bg-white text-slate-700 hover:bg-slate-50'}`}>
              <input type="radio" name="interval" value={miles} checked={interval === miles}
                disabled={loading} onChange={() => setIntervalMiles(miles)} className="sr-only" />
              {miles} mi
            </label>
          ))}
        </div>
        {errors.checkpoint_interval_miles && (
          <p className="mt-1 text-xs text-red-600">{errors.checkpoint_interval_miles}</p>
        )}
      </fieldset>

      <button type="submit" disabled={loading}
        className="w-full rounded-md bg-blue-600 px-4 py-2.5 text-sm font-semibold text-white shadow-sm hover:bg-blue-700 focus:outline-none focus:ring-2 focus:ring-blue-500 focus:ring-offset-2 disabled:cursor-wait disabled:bg-blue-400">
        {loading ? 'Evaluating routes…' : 'Find routes'}
      </button>
    </form>
  )
}
