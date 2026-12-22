import { describe, expect, it } from 'vitest'
import { buildParams } from './ToolForms'

const poly = { type: 'Polygon', coordinates: [[[68, 27], [68.4, 27], [68.4, 27.7], [68, 27]]] }
const place = { name: 'Larkana District', bbox: [68, 27, 68.4, 27.7], lat: 27.5, lon: 68.2, boundary: poly }

describe('buildParams', () => {
  it('sends the real outline for area analyses', () => {
    const p = buildParams('detection', place, { pre: { start: 'a', end: 'b' }, post: { start: 'c', end: 'd' } })
    expect(p.place).toEqual({ name: 'Larkana District', bbox: place.bbox, boundary: poly })
  })
  it('omits non-area boundaries and uses a point for forecasts', () => {
    const p = buildParams('risk', { ...place, boundary: { type: 'Point', coordinates: [68.2, 27.5] } }, {})
    expect(p.place.boundary).toBeUndefined()
    expect(buildParams('forecast', place, {}).place).toEqual({ name: 'Larkana District', lat: 27.5, lon: 68.2 })
  })
})

describe('validate area limits', () => {
  it('matches the server bbox formula per analysis kind', async () => {
    const { validate, bboxKm2 } = await import('./ToolForms')
    expect(Math.round(bboxKm2([68, 27, 68.4, 27.7]))).toBe(3082) // backend bbox_area_km2 gives 3082 too
    const big = { ...place, bbox: [67.8, 27, 68.6, 27.9] }
    const lf = { source: 'circle', radius: 1000, types: ['hospital'] }
    expect(validate('lifeline', big, lf).place).toMatch(/Lifeline supports up to 3,600 km²/)
    expect(validate('lifeline', place, lf).place).toBeUndefined()
    expect(validate('risk', big, {}).place).toBeUndefined()
  })
})

describe('lifeline flood circle', () => {
  const vashi = { name: 'Vashi', lat: 19.0758, lon: 72.9952, bbox: [72.975236, 19.055784, 73.015236, 19.095784] }
  it('defaults to a quarter of the shorter side and rejects circles that cover the whole place', async () => {
    const { defaultRadius, validate } = await import('./ToolForms')
    expect(defaultRadius(vashi.bbox)).toBe(1100)
    expect(defaultRadius([0, 0, 0.0001, 0.0001])).toBe(100)
    const f = { source: 'circle', types: ['hospital'] }
    expect(validate('lifeline', vashi, { ...f, radius: 3100 }).radius).toMatch(/covers all of Vashi/)
    expect(validate('lifeline', vashi, { ...f, radius: 1100 }).radius).toBeUndefined()
  })
})

describe('pins placed on the globe', () => {
  const vashi = { name: 'Vashi', lat: 19.0758, lon: 72.9952, bbox: [72.975236, 19.055784, 73.015236, 19.095784] }
  const f = { source: 'circle', radius: 800, types: ['hospital'] }
  it('uses the placed centre and route start', () => {
    const p = buildParams('lifeline', vashi, { ...f, center: { lat: 19.07, lon: 73.0 }, hub: { lat: 19.06, lon: 72.98 } })
    expect(p.flood).toEqual({ source: 'circle', lat: 19.07, lon: 73.0, radius_m: 800 })
    expect(p.hub).toEqual({ lat: 19.06, lon: 72.98 })
    expect(buildParams('lifeline', vashi, f).hub).toBeUndefined()
  })
  it('refuses pins outside the place', async () => {
    const { validate } = await import('./ToolForms')
    expect(validate('lifeline', vashi, { ...f, center: { lat: 20, lon: 73 } }).radius).toMatch(/outside Vashi/)
    expect(validate('lifeline', vashi, { ...f, hub: { lat: 19.07, lon: 74 } }).hub).toMatch(/outside Vashi/)
  })
})

describe('radar date limits', () => {
  it('refuses periods before Sentinel-1 data exists, as the server does', async () => {
    const { validateWindows } = await import('../../lib/dates')
    const e = validateWindows({ pre: { start: '2010-06-01', end: '2010-06-30' }, post: { start: '2010-08-25', end: '2010-09-10' } }, new Date('2026-12-22'))
    expect(e.pre).toMatch(/starts in 2015/)
    expect(e.post).toMatch(/starts in 2015/)
  })
})
