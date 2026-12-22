import { describe, expect, it } from 'vitest'
import { placeFromAnalysis } from './Workspace'

describe('placeFromAnalysis', () => {
  it('keeps the analysed place and its outline for chained analyses', () => {
    const boundary = { type: 'Polygon', coordinates: [[[0, 0], [1, 0], [1, 1], [0, 0]]] }
    const a = { place: { name: 'Larkana District', lat: 27.5, lon: 68.2, bbox: [68, 27, 68.4, 27.7] },
                params: { place: { name: 'Larkana District', bbox: [68, 27, 68.4, 27.7], boundary } } }
    expect(placeFromAnalysis(a)).toMatchObject({ name: 'Larkana District', bbox: [68, 27, 68.4, 27.7], boundary })
    expect(placeFromAnalysis(null)).toBeNull()
  })
})
