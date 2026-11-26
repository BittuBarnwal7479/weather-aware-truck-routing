import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import heatmapFixture from '../dev/devHeatmapFixture.json'
import { formatDateTime } from '../lib/format.js'
import HeatmapPanel from './HeatmapPanel.jsx'

const SETTINGS = { variable: 'wind_mph', hour: 0, visible: true }

function ready(mutate = (d) => d) {
  return { status: 'ready', data: mutate(structuredClone(heatmapFixture)), error: null }
}

describe('HeatmapPanel', () => {
  it('shows the slider time as offset and absolute local time', () => {
    render(<HeatmapPanel heatmap={ready()} settings={{ ...SETTINGS, hour: 5 }} onChange={vi.fn()} />)
    const label = screen.getByText(/Forecast hour:/)
    expect(label.textContent).toContain('+5 h')
    expect(label.textContent).toContain(formatDateTime(heatmapFixture.hour_times[5]))
    const slider = screen.getByRole('slider')
    expect([slider.min, slider.max, slider.step, slider.value]).toEqual(['0', '48', '1', '5'])
  })

  it('reports slider and variable changes', () => {
    const onChange = vi.fn()
    render(<HeatmapPanel heatmap={ready()} settings={SETTINGS} onChange={onChange} />)
    fireEvent.change(screen.getByRole('slider'), { target: { value: '12' } })
    expect(onChange).toHaveBeenLastCalledWith({ hour: 12 })
    fireEvent.click(screen.getByLabelText('Snow'))
    expect(onChange).toHaveBeenLastCalledWith({ variable: 'snow_in_hr' })
    fireEvent.click(screen.getByRole('checkbox', { name: 'Weather heatmap' }))
    expect(onChange).toHaveBeenLastCalledWith({ visible: false })
  })

  it('legend shows the backend-derived bands with units and the load note', () => {
    render(<HeatmapPanel heatmap={ready()} settings={SETTINGS} onChange={vi.fn()} />)
    for (const band of heatmapFixture.legend.wind_mph.bands) {
      expect(screen.getAllByText(new RegExp(band.text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'))).length).toBeGreaterThan(0)
    }
    expect(screen.getByText(/Wind \(mph\)/)).toBeTruthy()
    expect(screen.getByText(heatmapFixture.legend.wind_mph.load_note)).toBeTruthy()
    expect(screen.getByText('No forecast')).toBeTruthy()
  })

  it('rain legend uses in/hr and its own bands', () => {
    render(<HeatmapPanel heatmap={ready()} settings={{ ...SETTINGS, variable: 'rain_in_hr' }} onChange={vi.fn()} />)
    expect(screen.getByText(/Rain \(in\/hr\)/)).toBeTruthy()
    expect(screen.getByText(/> 1\.00 in\/hr/)).toBeTruthy()
  })

  it('explains the common-hour vs arrival-hour difference and the model-grid caveat', () => {
    render(<HeatmapPanel heatmap={ready()} settings={SETTINGS} onChange={vi.fn()} />)
    expect(screen.getByText(/own arrival hour/)).toBeTruthy()
    expect(screen.getByText(/not an observation at the exact centre/)).toBeTruthy()
  })

  it('flags an hour with no forecast for the selected variable only', () => {
    const heatmap = ready((d) => {
      d.available.rain_in_hr[3] = false
      return d
    })
    const { rerender } = render(<HeatmapPanel heatmap={heatmap} settings={{ ...SETTINGS, variable: 'rain_in_hr', hour: 3 }} onChange={vi.fn()} />)
    expect(screen.getByText(/No rain forecast for this hour/)).toBeTruthy()
    rerender(<HeatmapPanel heatmap={heatmap} settings={{ ...SETTINGS, variable: 'wind_mph', hour: 3 }} onChange={vi.fn()} />)
    expect(screen.queryByText(/forecast for this hour/)).toBeNull()
  })

  it('flags hours beyond the 16-day range', () => {
    const heatmap = ready((d) => {
      d.beyond_forecast_range[48] = true
      return d
    })
    render(<HeatmapPanel heatmap={heatmap} settings={{ ...SETTINGS, hour: 48 }} onChange={vi.fn()} />)
    expect(screen.getByText(/beyond the 16-day forecast range/)).toBeTruthy()
  })

  it('loading and error states; errors say routes are unaffected', () => {
    const { rerender } = render(<HeatmapPanel heatmap={{ status: 'loading' }} settings={SETTINGS} onChange={vi.fn()} />)
    expect(screen.getByText(/Loading 48-hour weather/)).toBeTruthy()
    rerender(<HeatmapPanel heatmap={{ status: 'error', error: { message: 'Open-Meteo rate limit reached.' } }}
      settings={SETTINGS} onChange={vi.fn()} />)
    expect(screen.getByRole('alert').textContent).toContain('Route results are not affected')
  })
})
