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
