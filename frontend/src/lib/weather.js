// Open-Meteo's free allowance is counted per internet address. The server shares its address with other sites on the
// same host, so the visitor's browser fetches the weather and the server checks it, then scores it.
const FORECAST = 'https://api.open-meteo.com/v1/forecast'
const FLOOD = 'https://flood-api.open-meteo.com/v1/flood'
const PAST = 31, AHEAD = 7, GRID = 6

async function get(url, query) {
  const r = await fetch(`${url}?${new URLSearchParams(query)}`, { signal: AbortSignal.timeout(15000) })
  if (!r.ok) throw new Error(`HTTP ${r.status}`)
  return r.json()
}
// The model's rain can come back as -0.1 mm (rounding noise); the server refuses values that cannot be real.
const nonNeg = (x) => (x == null ? null : Math.max(0, x))
const mean = (xs) => { const v = xs.filter((x) => x != null); return v.length ? v.reduce((a, b) => a + b, 0) / v.length : null }

/** Hourly soil moisture and daily rain and river flow as one row per day. */
export function dailyRows(w, flood) {
  const flow = new Map((flood?.daily?.time || []).map((d, i) => [d, flood.daily.river_discharge[i]]))
  const hours = new Map()
  w.hourly.time.forEach((t, i) => { const d = t.slice(0, 10); if (!hours.has(d)) hours.set(d, []); hours.get(d).push(i) })
  const soil = (d, k) => mean((hours.get(d) || []).map((i) => w.hourly[k][i]))
  return w.daily.time.map((date, i) => ({
    date, precip_mm: nonNeg(w.daily.precipitation_sum[i]), sm1: nonNeg(soil(date, 'soil_moisture_0_to_7cm')), sm2: nonNeg(soil(date, 'soil_moisture_7_to_28cm')), discharge: nonNeg(flow.get(date)),
  }))
}

/** Even points over a [w, s, e, n] box, at cell centres. */
export const gridPoints = ([w, s, e, n]) => Array.from({ length: GRID * GRID }, (_, i) => ({
  lat: +(s + ((n - s) * (Math.floor(i / GRID) + 0.5)) / GRID).toFixed(4), lon: +(w + ((e - w) * ((i % GRID) + 0.5)) / GRID).toFixed(4),
}))

async function pointWeather({ lat, lon }) {
  const at = { latitude: lat, longitude: lon, past_days: PAST, forecast_days: AHEAD }
  const [w, flood] = await Promise.all([
    get(FORECAST, { ...at, models: 'ecmwf_ifs025', timezone: 'GMT', daily: 'precipitation_sum', hourly: 'soil_moisture_0_to_7cm,soil_moisture_7_to_28cm' }),
    get(FLOOD, { ...at, daily: 'river_discharge' }).catch(() => null), // no river data: the model has a flag for that
  ])
  return { days: dailyRows(w, flood), elevation_m: w.elevation ?? 0 }
}
async function areaRain(bbox) {
  const pts = gridPoints(bbox)
  const d = await get(FORECAST, { latitude: pts.map((p) => p.lat).join(), longitude: pts.map((p) => p.lon).join(), daily: 'precipitation_sum', forecast_days: 3, timezone: 'UTC' })
  return pts.map((p, i) => ({ ...p, mm: d[i].daily.precipitation_sum.reduce((a, b) => a + Math.max(0, b || 0), 0) }))
}

/** Params with weather attached for the kinds that use it. If it cannot be fetched here, the server tries itself. */
export async function withWeather(kind, params) {
  try {
    if (kind === 'forecast') return { ...params, weather: await pointWeather(params.place) }
    if (kind === 'risk') return { ...params, rain: await areaRain(params.place.bbox) }
  } catch { /* fall through */ }
  return params
}
