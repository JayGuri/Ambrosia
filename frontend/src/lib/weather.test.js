import { afterEach, describe, expect, it, vi } from 'vitest'
import { dailyRows, gridPoints, withWeather } from './weather'

afterEach(() => vi.unstubAllGlobals())

describe('weather', () => {
  it('averages hourly soil moisture per day and lines up river flow by date', () => {
    const w = { daily: { time: ['2026-01-01', '2026-01-02'], precipitation_sum: [1, -0.1] }, hourly: { time: ['2026-01-01T00:00', '2026-01-01T01:00', '2026-01-02T00:00'], soil_moisture_0_to_7cm: [0.2, 0.4, null], soil_moisture_7_to_28cm: [0.1, null, 0.3] } }
    const rows = dailyRows(w, { daily: { time: ['2026-01-02'], river_discharge: [5] } })
    expect(rows[0]).toEqual({ date: '2026-01-01', precip_mm: 1, sm1: expect.closeTo(0.3), sm2: 0.1, discharge: null })
    expect(rows[1]).toEqual({ date: '2026-01-02', precip_mm: 0, sm1: null, sm2: 0.3, discharge: 5 })
  })
  it('keeps grid points inside the area', () => {
    const p = gridPoints([10, 20, 11, 22])
    expect(p).toHaveLength(36)
    expect(p.every((x) => x.lon > 10 && x.lon < 11 && x.lat > 20 && x.lat < 22)).toBe(true)
  })
  it('sends the request without weather when the browser cannot fetch it', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('blocked')))
    const params = { place: { lat: 1, lon: 2 } }
    expect(await withWeather('forecast', params)).toBe(params)
  })
})
