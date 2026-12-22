import { day, fmt, signal, when } from '../../lib/format'

const span = (w) => (w ? `${day(w.start)} to ${day(w.end)}` : '–')
const yearsOf = (...ws) => [...new Set(ws.filter(Boolean).flatMap((w) => [w.start.slice(0, 4), w.end.slice(0, 4)]))].join(', ')

/** "How this was run": the periods, inputs and settings behind a result, as [label, value] rows. */
export function runLines(a) {
  const r = a.result || {}, p = a.params || {}
  const rows = [['Run', when(a.created_at)]]
  if (a.kind === 'detection') rows.push(
    ['Reference period', span(p.pre)], ['Period checked', span(p.post)],
    ['Radar passes', `${r.stats?.scenes_pre ?? '–'} in the reference period, ${r.stats?.scenes_post ?? '–'} in the period checked (${r.stats?.orbit || '–'} orbit)`],
    ['Change threshold', `${fmt(r.stats?.threshold_db, 2)} dB (${r.stats?.threshold_method === 'otsu' ? 'chosen from the data' : 'fixed fallback'})`],
    ['Resolution', `${r.stats?.resolution_m ?? '–'} m`])
  if (a.kind === 'forecast') rows.push(
    ['Days covered', r.days?.length ? span({ start: r.days[0].date, end: r.days.at(-1).date }) : '–'],
    ['Highest signal', r.peak ? `${signal(r.peak.probability)} on ${day(r.peak.date)}` : '–'],
    ['Model skill', r.model?.roc_auc ? `ROC-AUC ${fmt(r.model.roc_auc, 2)} on held-out flood events` : '–'])
  if (a.kind === 'risk') rows.push(
    ['Units', `${r.districts?.length ?? '–'} ${r.unit_label || 'district'}s from ${r.boundary_source || '–'}`],
    ['Forecast rain', r.rain_window ? span(r.rain_window) : 'Not available for this run'],
    ['Weights', r.weights ? `hazard ${Math.round(r.weights.hazard * 100)}%, exposure ${Math.round(r.weights.exposure * 100)}%, vulnerability ${Math.round(r.weights.vulnerability * 100)}%` : '–'])
  if (a.kind === 'lifeline') rows.push(
    ['Flood area', p.flood?.source === 'circle' ? `Scenario: a ${fmt(p.flood.radius_m / 1000, 1)} km circle at ${p.flood.lat.toFixed(4)}, ${p.flood.lon.toFixed(4)} (not an observed flood)` : 'Flood outline from one of your detections'],
    ['Routes start at', r.hub ? `${r.hub.lat.toFixed(4)}, ${r.hub.lon.toFixed(4)}${r.hub.moved_km > 0.05 ? ` (moved ${fmt(r.hub.moved_km, 1)} km to the nearest dry road)` : ''}` : '–'],
    ['Facility types', (p.facility_types || []).map((t) => t.replace('_', ' ')).join(', ') || '–'])
  return rows
}

/** Data sources with the attribution their licences ask for. */
export function sources(a) {
  const p = a.params || {}, r = a.result || {}
  if (a.kind === 'detection') return [
    `Contains modified Copernicus Sentinel data ${yearsOf(p.pre, p.post)} (Sentinel-1 RTC, processed by Microsoft Planetary Computer).`,
    'Permanent water: EC JRC Global Surface Water (Pekel et al., 2016).',
    'Terrain: Copernicus DEM GLO-30, provided under COPERNICUS by the European Union and ESA.']
  if (a.kind === 'forecast') return [
    'Weather: ECMWF IFS forecasts via Open-Meteo (CC BY 4.0).', 'River discharge: GloFAS via the Open-Meteo Flood API (CC BY 4.0).',
    'Model trained on flood events from GDACS (European Commission JRC).']
  if (a.kind === 'risk') return [
    `Boundaries: ${r.boundary_source === 'geoBoundaries' ? 'geoBoundaries (CC BY 4.0)' : r.boundary_source === 'OpenStreetMap' ? '© OpenStreetMap contributors (ODbL)' : r.boundary_source || '–'}.`,
    'Population: Meta High Resolution Settlement Layer (CC BY 4.0). Built-up land: ESA WorldCover (CC BY 4.0).',
    'Terrain: Copernicus DEM GLO-90. Flood history: EC JRC Global Surface Water. Rain: ECMWF via Open-Meteo (CC BY 4.0).',
    'Hospitals: © OpenStreetMap contributors (ODbL).']
  return ['Roads and facilities: © OpenStreetMap contributors (ODbL), via the Overpass API.',
    ...(p.flood?.source === 'circle' ? [] : ['Flood outline: contains modified Copernicus Sentinel data, from your flood detection.'])]
}

/** The analysis's main GeoJSON file name, if it has one. */
export const geojsonFile = (a) => a.result?.flood_geojson_file || a.result?.districts_file || a.result?.layers_file || null

/** The report's main table as CSV rows (header first). */
export function csvRows(a) {
  const r = a.result
  if (a.kind === 'detection') return [['patch', 'area_km2', 'lat', 'lon', 'level'], ...r.patches.map((x) => [x.id, x.area_km2, x.lat, x.lon, x.level])]
  if (a.kind === 'forecast') return [['date', 'flood_signal_0_100', 'level', 'rain_mm', 'rain_72h_mm', 'soil_moisture', 'discharge_vs_median'], ...r.days.map((d) => [d.date, Math.round(d.probability * 100), d.level, d.precip_mm, d.precip_72h_mm, d.soil_moisture, d.discharge_ratio])]
  if (a.kind === 'risk') return [['name', 'score', 'from_rain', 'level', 'population', 'low_lying_pct', 'built_pct', 'rain_72h_mm', 'hospitals', 'drivers'], ...r.districts.map((d) => [d.name, d.score, d.rain_points, d.level, d.population, d.low_lying_pct, d.built_pct, d.rain_72h_mm, d.hospitals, d.drivers.join('; ')])]
  return [['name', 'type', 'status', 'in_flood_area', 'normal_route_m', 'crisis_route_m', 'detour_factor', 'lat', 'lon'], ...r.facilities.map((f) => [f.name, f.type, f.status, f.flooded, f.baseline_m, f.crisis_m, f.detour_factor, f.lat, f.lon])]
}

/** RFC 4180 CSV. Text that a spreadsheet would run as a formula (OSM names are user-written) gets a ' prefix. */
export const toCsv = (rows) => rows.map((row) => row.map((v) => {
  let s = v == null ? '' : String(v)
  if (typeof v === 'string' && /^[=+\-@\t\r]/.test(s)) s = `'${s}`
  return /[",\r\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s
}).join(',')).join('\r\n')

/** How to read the four radar panels, with the extent they cover. */
export function panelKey(bbox) {
  const [w, s, e, n] = bbox
  const kmW = (e - w) * 111.32 * Math.cos(((s + n) / 2) * Math.PI / 180), kmH = (n - s) * 111.32
  return [
    `Each panel covers about ${Math.round(kmW)} × ${Math.round(kmH)} km, north up.`,
    'Before and after: radar brightness. Water is smooth and reflects the signal away, so it looks dark.',
    'Change: red is darker after (likely new water; full red at 10 dB or more), blue is brighter after, white is little change.',
    'Detected flood: the after image, with newly flooded land in cyan and permanent rivers and lakes in dark blue.',
  ]
}
