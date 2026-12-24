import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { places } from '../api/endpoints'
import { placeOutline, searchPlaces } from './geocode'

vi.mock('../api/endpoints', () => ({ places: { search: vi.fn(), lookup: vi.fn() } }))
const reply = (body, ok = true) => ({ ok, status: ok ? 200 : 629, json: async () => body })
const feature = (name, osm_key, osm_value, extra) => ({ geometry: { coordinates: [74.2, 16.7] }, properties: { name, osm_key, osm_value, osm_type: 'N', osm_id: 1, country: 'India', countrycode: 'IN', ...extra } })
const live = () => new AbortController().signal
beforeEach(() => vi.clearAllMocks())
afterEach(() => vi.unstubAllGlobals())

it('searches from the browser, areas first, without touching the server', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(reply({ features: [
    feature('Kolhapur Airport', 'aeroway', 'aerodrome'), feature('Kolhapur', 'place', 'city'),
    feature('Kolhapur District', 'boundary', 'administrative', { type: 'county', osm_type: 'R', osm_id: 9, extent: [73.7, 17.2, 74.7, 15.7] })] })))
  const [city, district, airport] = await searchPlaces('kolhapur', live())
  expect([city.name, district.name, airport.name]).toEqual(['Kolhapur', 'Kolhapur District', 'Kolhapur Airport'])
  expect(district).toMatchObject({ bbox: [73.7, 15.7, 74.7, 17.2], kind: 'district', osm_type: 'relation', osm_id: 9, country: 'IN' })
  expect(city.bbox[0]).toBeLessThan(74.2)
  expect(places.search).not.toHaveBeenCalled()
})
it('asks the server when the browser is refused or finds nothing', async () => {
  places.search.mockResolvedValue({ items: [{ name: 'Vashi' }] })
  for (const r of [reply({}, false), reply({ features: [] })]) {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(r))
    expect(await searchPlaces('vashi', live())).toEqual([{ name: 'Vashi' }])
  }
})
it('fetches the outline itself when the server cannot, simplified until the server accepts it', async () => {
  places.lookup.mockRejectedValue(new Error('503'))
  const item = (n) => [{ boundingbox: ['15', '17', '73', '75'], geojson: { type: 'Polygon', coordinates: [Array.from({ length: n }, () => [74, 16])] } }]
  vi.stubGlobal('fetch', vi.fn().mockResolvedValueOnce(reply(item(9000))).mockResolvedValueOnce(reply(item(800))))
  const got = await placeOutline({ osm_type: 'relation', osm_id: 9 })
  expect(got.bbox).toEqual([73, 15, 75, 17])
  expect(got.boundary.coordinates[0]).toHaveLength(800)
  vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('blocked')))
  expect(await placeOutline({ osm_type: 'relation', osm_id: 9 })).toBeNull()
})
