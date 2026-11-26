import { localInputToIso } from './departure.js'

// Client-side checks only catch obvious mistakes; the API is the authority
// (docs/API.md) and its field errors are shown through `serverErrors`.
export function validateTrip({ origin, destination, departure, load }) {
  const errors = {}
  if (!origin) errors.origin = 'Choose an origin.'
  if (!destination) errors.destination = 'Choose a destination.'
  if (!localInputToIso(departure)) errors.departure_time = 'Enter a departure date and time.'
  const loadText = String(load).trim()
  const loadNumber = Number(loadText)
  if (loadText === '' || !Number.isFinite(loadNumber)) errors.load_lb = 'Enter the load weight in pounds.'
  else if (loadNumber < 0) errors.load_lb = 'Load weight cannot be negative.'
  return errors
}
