import { places } from '../api/endpoints'

// Photon and Nominatim limit use per internet address, and the server shares its address with other sites on the same
// host. So the visitor's browser asks first and the server is the fallback. Mirrors backend/app/services/places.py.
const PHOTON = 'https://photon.komoot.io/api/'
const NOMINATIM = 'https://nominatim.openstreetmap.org/lookup'
const AREAS = ['boundary', 'place'], WATER = ['natural', 'waterway', 'water', 'landuse']
const KINDS = { state: 'province or state', province: 'province or state', state_district: 'district', county: 'district', city_district: 'city district', borough: 'city district', suburb: 'neighbourhood', quarter: 'neighbourhood', hamlet: 'village', isolated_dwelling: 'village' }
const POINT_BOX = { city: 0.08, town: 0.04 } // half-width in degrees around a place mapped as a point
const MAX_POINTS = 4000 // the server refuses outlines above 5,000

async function get(url, query, signal) {
  const r = await fetch(`${url}?${new URLSearchParams(query)}`, { signal })
  if (!r.ok) throw new Error(`HTTP ${r.status}`)
  return r.json()
}

export function toPlace({ properties: p, geometry }) {
  const [lon, lat] = geometry.coordinates
  const r = POINT_BOX[p.osm_value] || 0.02
  const [w, n, e, s] = p.extent || [lon - r, lat + r, lon + r, lat - r]
  const kind = (p.osm_value === 'administrative' ? p.type : p.osm_value) || 'place'
  return {
    name: p.name, display_name: [...new Set([p.name, p.district, p.city, p.county, p.state, p.country].filter(Boolean))].join(', '),
    lat, lon, bbox: [w, s, e, n], kind: KINDS[kind] || kind.replaceAll('_', ' '), country: p.countrycode || null,
    osm_type: { N: 'node', W: 'way', R: 'relation' }[p.osm_type] || null, osm_id: p.osm_id ?? null, area_km2: null, boundary: null,
  }
}

/** Places matching `q`: areas first, then water, then everything else, each in Photon's own order. */
export async function searchPlaces(q, signal) {
  try {
    const { features } = await get(PHOTON, { q, limit: 15, lang: 'en' }, AbortSignal.any([signal, AbortSignal.timeout(6000)]))
    const group = (f) => (AREAS.includes(f.properties.osm_key) ? 0 : WATER.includes(f.properties.osm_key) ? 1 : 2)
    const found = features.filter((f) => f.properties.name).sort((a, b) => group(a) - group(b)).slice(0, 6).map(toPlace)
    if (found.length) return found
  } catch (e) {
    if (signal.aborted) throw e
  }
  return (await places.search(q, signal)).items
}

const count = (c) => (typeof c[0] === 'number' ? 1 : c.reduce((n, x) => n + count(x), 0))

/** The real outline and box of a found place, or null when nobody can supply it. */
export async function placeOutline(p) {
  try { return (await places.lookup(p, AbortSignal.timeout(6000))).place } catch { /* ask OpenStreetMap from here */ }
  try {
    const signal = AbortSignal.timeout(8000)
    for (const polygon_threshold of [0.0005, 0.003, 0.02]) {
      const [x] = await get(NOMINATIM, { osm_ids: `${p.osm_type[0].toUpperCase()}${p.osm_id}`, format: 'jsonv2', polygon_geojson: 1, polygon_threshold }, signal)
      const [s, n, w, e] = x.boundingbox.map(Number)
      const area = ['Polygon', 'MultiPolygon'].includes(x.geojson?.type)
      if (!area || count(x.geojson.coordinates) <= MAX_POINTS) return { bbox: [w, s, e, n], boundary: area ? x.geojson : null, area_km2: null }
    }
  } catch { /* fall through */ }
  return null
}
