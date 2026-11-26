import { act, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { DEBOUNCE_MS } from '../api/geocode.js'
import LocationInput from './LocationInput.jsx'

const TOKEN = 'pk.test-not-real'

function geocodeResponse(...names) {
  return {
    ok: true,
    status: 200,
    json: async () => ({
      features: names.map((name, i) => ({
        geometry: { coordinates: [-87 - i, 41 + i] },
        properties: { mapbox_id: name, full_address: name },
      })),
    }),
  }
}

describe('LocationInput', () => {
  beforeEach(() => vi.useFakeTimers())
  afterEach(() => vi.useRealTimers())

  it('typed coordinates select a location without searching', () => {
    const onChange = vi.fn()
    const fetchImpl = vi.fn()
    render(<LocationInput label="Origin" value={null} onChange={onChange} token={TOKEN} fetchImpl={fetchImpl} />)
    fireEvent.change(screen.getByLabelText('Origin'), { target: { value: '41.8781, -87.6298' } })
    vi.advanceTimersByTime(DEBOUNCE_MS * 2)
    expect(fetchImpl).not.toHaveBeenCalled()
    expect(onChange).toHaveBeenLastCalledWith({ lat: 41.8781, lon: -87.6298, label: '41.87810, -87.62980' })
  })

  it('searches after the debounce and selects a suggestion', async () => {
    const onChange = vi.fn()
    const fetchImpl = vi.fn(async () => geocodeResponse('Chicago, Illinois, United States', 'Chicago Heights, Illinois'))
    render(<LocationInput label="Origin" value={null} onChange={onChange} token={TOKEN} fetchImpl={fetchImpl} />)
    fireEvent.change(screen.getByLabelText('Origin'), { target: { value: 'Chicago' } })
    expect(onChange).toHaveBeenLastCalledWith(null)
    await act(async () => { await vi.advanceTimersByTimeAsync(DEBOUNCE_MS) })
    expect(fetchImpl).toHaveBeenCalledTimes(1)
    fireEvent.click(screen.getByRole('button', { name: 'Chicago, Illinois, United States' }))
    expect(onChange).toHaveBeenLastCalledWith({ lat: 41, lon: -87, label: 'Chicago, Illinois, United States' })
    expect(screen.queryByRole('listbox')).toBeNull()
  })

  it('shows a message when search is rate limited', async () => {
    const fetchImpl = vi.fn(async () => ({ ok: false, status: 429, json: async () => ({}) }))
    render(<LocationInput label="Origin" value={null} onChange={vi.fn()} token={TOKEN} fetchImpl={fetchImpl} />)
    fireEvent.change(screen.getByLabelText('Origin'), { target: { value: 'Chicago' } })
    await act(async () => { await vi.advanceTimersByTimeAsync(DEBOUNCE_MS) })
    expect(screen.getByText(/rate limit reached/)).toBeTruthy()
  })

  it('without a token it never calls the geocoder', () => {
    const fetchImpl = vi.fn()
    render(<LocationInput label="Origin" value={null} onChange={vi.fn()} token={null} fetchImpl={fetchImpl} />)
    fireEvent.change(screen.getByLabelText('Origin'), { target: { value: 'Chicago' } })
    vi.advanceTimersByTime(DEBOUNCE_MS * 2)
    expect(fetchImpl).not.toHaveBeenCalled()
  })
})
