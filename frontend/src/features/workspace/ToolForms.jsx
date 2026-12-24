import { useEffect, useMemo, useState } from 'react'
import { analyses } from '../../api/endpoints'
import { ApiError } from '../../api/client'
import { Button, Field, Select, onTabKeys } from '../../components/ui'
import { useSession } from '../../app/session'
import { DATE_PRESETS, presetWindows, validateWindows } from '../../lib/dates'
import { KIND_LABEL, ymd, when } from '../../lib/format'
import { useQuery } from '../../lib/useQuery'
import { withWeather } from '../../lib/weather'
import { sendMap } from '../../lib/osm'
import { toast } from '../../app/toast'

export const TOOLS = ['detection', 'forecast', 'risk', 'lifeline']
const BLURB = {
  detection: 'Find newly flooded land from Sentinel-1 radar by comparing a reference period with the period you want to check.',
  forecast: 'A 7-day flood signal at the place centre from ECMWF forecasts, soil moisture and river discharge.',
  risk: 'Rank the districts inside this place by hazard, exposure and vulnerability.',
  lifeline: 'See which hospitals and schools are cut off by road, and which flooded roads to reopen first.',
}
const FACILITIES = [['hospital', 'Hospitals'], ['clinic', 'Clinics'], ['school', 'Schools'], ['fire_station', 'Fire stations'], ['police', 'Police'], ['shelter', 'Shelters']]
// Mirrors backend LIMITS_KM2 and bbox_area_km2 (schemas.py): the server limits on the bounding box, not the outline.
export const LIMITS_KM2 = { detection: 25000, risk: 400000, lifeline: 3600 }
export const bboxKm2 = ([w, s, e, n]) => Math.abs(e - w) * 111.32 * Math.abs(n - s) * 111.32 * Math.cos(((s + n) / 2) * Math.PI / 180)
// Sides of the place box in metres, and a default flood circle a quarter of the shorter side (a fixed 3 km
// swallowed whole neighbourhoods, leaving no dry road to route from).
const sidesM = ([w, s, e, n]) => [Math.abs(e - w) * 111320 * Math.cos(((s + n) / 2) * Math.PI / 180), Math.abs(n - s) * 110570]
export const defaultRadius = (bbox) => Math.min(20000, Math.max(100, Math.round(Math.min(...sidesM(bbox)) / 4 / 100) * 100))
const LABEL = { detection: "Detection", risk: "District risk", lifeline: "Lifeline" }

export function buildParams(kind, place, f) {
  const c = f.center || { lat: place.lat, lon: place.lon }
  const area = ['Polygon', 'MultiPolygon'].includes(place.boundary?.type)
  // The real outline, so analyses count only inside the chosen place rather than its bounding box.
  const base = { name: place.name, bbox: place.bbox, ...(area ? { boundary: place.boundary } : {}) }
  if (kind === 'detection') return { place: base, pre: f.pre, post: f.post }
  if (kind === 'forecast') return { place: { name: place.name, lat: place.lat, lon: place.lon } }
  if (kind === 'risk') return { place: { ...base, ...(place.country ? { country: place.country } : {}), ...(place.osm_type && place.osm_id ? { osm_type: place.osm_type, osm_id: place.osm_id } : {}) } }
  return {
    place: base,
    flood: f.source === 'detection' ? { source: 'detection', analysis_id: f.detectionId } : { source: 'circle', lat: c.lat, lon: c.lon, radius_m: Number(f.radius) },
    ...(f.hub ? { hub: f.hub } : {}),
    facility_types: f.types,
  }
}

// Keys a form field displays an error for; any other server error is shown under the Run button.
const FIELD_KEYS = new Set(['place', 'pre', 'post', 'radius', 'hub', 'types', 'detectionId'])

export function validate(kind, place, f) {
  const e = {}
  if (!place) { e.place = 'Search for and choose a place first.'; return e }
  if (kind !== 'forecast' && !place.bbox) e.place = 'This place has no extent. Pick another result.'
  if (kind === 'detection') {
    Object.assign(e, validateWindows(f))
  }
  if (kind !== 'forecast' && place.bbox && bboxKm2(place.bbox) < 1) e.place = `${place.name} is smaller than 1 km² (a building or street?). Choose a town, district or region.`
  if (LIMITS_KM2[kind] && place.bbox && bboxKm2(place.bbox) > LIMITS_KM2[kind]) {
    e.place = `This area spans ${Math.round(bboxKm2(place.bbox)).toLocaleString()} km². ${LABEL[kind]} supports up to ${LIMITS_KM2[kind].toLocaleString()} km², so choose a smaller place.`
  }
  if (kind === 'lifeline') {
    if (f.source === 'detection' && !f.detectionId) e.detectionId = 'Choose one of your succeeded detections.'
    if (f.source === 'circle' && !(f.radius >= 100 && f.radius <= 20000)) e.radius = 'Radius must be 100 to 20,000 m.'
    else if (f.source === 'circle' && place.bbox && f.radius >= Math.hypot(...sidesM(place.bbox)) / 2) e.radius = `This circle covers all of ${place.name}, leaving no dry roads to compare. Try about ${defaultRadius(place.bbox).toLocaleString()} m.`
    const inside = (p) => !place.bbox || (p.lon >= place.bbox[0] && p.lon <= place.bbox[2] && p.lat >= place.bbox[1] && p.lat <= place.bbox[3])
    if (f.source === 'circle' && f.center && !inside(f.center)) e.radius = `The circle centre is outside ${place.name}. Place it inside the outlined area.`
    if (f.hub && !inside(f.hub)) e.hub = `The route start is outside ${place.name}. Place it inside the outlined area.`
    if (!f.types.length) e.types = 'Select at least one facility type.'
  }
  return e
}

function PinControl({ label, value, active, onPick, onClear, fallback }) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
      <span><span className="text-ivory/80">{label}:</span> <span className="text-mute">{value ? `${value.lat.toFixed(4)}, ${value.lon.toFixed(4)}` : fallback}</span></span>
      <span className="flex gap-1">
        <Button type="button" variant="quiet" className="min-h-[36px] px-2" aria-pressed={active} onClick={onPick}>{active ? 'Click the globe…' : 'Place on globe'}</Button>
        {value && <Button type="button" variant="quiet" className="min-h-[36px] px-2" onClick={onClear}>Reset</Button>}
      </span>
    </div>
  )
}

function Usage() {
  const u = useSession((s) => s.user?.usage)
  if (!u) return null
  const left = Math.max(0, u.daily_limit - u.analyses_today)
  return <p className="text-center text-xs text-mute">{u.analyses_today} of {u.daily_limit} analyses used today{left === 0 ? ' · the limit resets at midnight UTC' : ''}. Failed runs caused by a data provider do not count.</p>
}

export default function ToolForm({ place, onSubmitted, initial, pins = {}, pick, onPick, onClearPin, onCircle }) {
  const [kind, setKind] = useState(initial?.kind || 'detection')
  const p30 = useMemo(() => presetWindows(30), [])
  const [f, setF] = useState({ preset: '30', ...p30, source: 'circle', radius: 3000, detectionId: initial?.detectionId || '', types: ['hospital', 'school'] })
  const [errors, setErrors] = useState({})
  useEffect(() => { if (place?.bbox) setF((x) => ({ ...x, radius: defaultRadius(place.bbox) })) }, [place?.bbox?.join()]) // eslint-disable-line react-hooks/exhaustive-deps
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    if (!initial?.kind) return
    setKind(initial.kind)
    setF((x) => (initial.pre ? { ...x, preset: 'custom', pre: initial.pre, post: initial.post } : { ...x, source: 'detection', detectionId: initial.detectionId }))
  }, [initial])
  const dets = useQuery(() => (kind === 'lifeline' ? analyses.list({ kind: 'detection', status: 'succeeded', limit: 50 }) : Promise.resolve(null)), [kind])
  const set = (k, v) => setF((x) => ({ ...x, [k]: v }))
  const win = (w, k) => (e) => set(w, { ...f[w], [k]: e.target.value })
  const fx = { ...f, center: pins.center, hub: pins.hub } // pins placed on the globe
  const blocker = Object.values(validate(kind, place, fx))[0] // the first reason Run is off, shown beside it
  const previewing = kind === 'lifeline' && f.source === 'circle' && place?.bbox
  const cLat = pins.center?.lat ?? place?.lat, cLon = pins.center?.lon ?? place?.lon
  useEffect(() => { onCircle?.(previewing && Number(f.radius) >= 100 ? { lat: cLat, lon: cLon, radius: Number(f.radius) } : null) }, [previewing, cLat, cLon, f.radius]) // eslint-disable-line react-hooks/exhaustive-deps

  async function submit(e) {
    e.preventDefault()
    const errs = validate(kind, place, fx)
    setErrors(errs)
    if (Object.keys(errs).length) return
    setBusy(true)
    try {
      const params = buildParams(kind, place, fx)
      const [ready] = await Promise.all([withWeather(kind, params), sendMap(kind, params)])
      const { analysis } = await analyses.create(kind, ready)
      onSubmitted(analysis)
      useSession.getState().refresh()
    } catch (err) {
      // Server rejections stay on screen: beside the field they name, or under the Run button. The toast is extra.
      const mapped = err instanceof ApiError && err.fields
        ? Object.fromEntries(Object.entries(err.fields).map(([k, v]) => [k.split('.').pop(), v]).filter(([k]) => FIELD_KEYS.has(k)))
        : {}
      setErrors(Object.keys(mapped).length ? mapped : { form: err.message })
      toast(err.message, 'error')
    } finally { setBusy(false) }
  }

  return (
    <form onSubmit={submit} noValidate className="space-y-5">
      <div role="tablist" aria-label="Analysis type" onKeyDown={onTabKeys} className="grid grid-cols-2 gap-1">
        {TOOLS.map((t) => (
          <button type="button" key={t} role="tab" id={`tool-${t}`} aria-controls="tool-panel" tabIndex={kind === t ? 0 : -1} aria-selected={kind === t} onClick={() => { setKind(t); setErrors({}) }}
            className={`min-h-[44px] border px-2 text-sm transition-colors ${kind === t ? 'border-gold bg-gold/10 text-gold' : 'border-hair text-mute hover:text-ivory'}`}>{KIND_LABEL[t]}</button>
        ))}
      </div>
      <div id="tool-panel" role="tabpanel" aria-labelledby={`tool-${kind}`} className="space-y-5">
      <p className="text-sm text-mute">{BLURB[kind]}</p>
      {errors.place && <p role="alert" className="text-sm text-sev-severe">{errors.place}</p>}

      {kind === 'detection' && (
        <fieldset className="space-y-4">
          <legend className="sr-only">Date windows</legend>
          <Select label="Preset" value={f.preset} onChange={(e) => { const pr = DATE_PRESETS.find((x) => x.id === e.target.value); setF({ ...f, preset: pr?.id || 'custom', ...(pr ? presetWindows(pr.len) : {}) }) }}>
            {DATE_PRESETS.map((x) => <option key={x.id} value={x.id}>{x.label}</option>)}<option value="custom">Custom dates</option>
          </Select>
          {[['pre', 'Reference period (normal conditions)'], ['post', 'Period to check']].map(([w, label]) => (
            <div key={w}>
              <p className="mb-1.5 text-sm text-ivory/80">{label}</p>
              <div className="grid grid-cols-2 gap-2">
                <Field label="From" type="date" max={ymd(new Date())} value={f[w].start} onChange={(e) => { win(w, 'start')(e); set('preset', 'custom') }} />
                <Field label="To" type="date" max={ymd(new Date())} value={f[w].end} onChange={(e) => { win(w, 'end')(e); set('preset', 'custom') }} />
              </div>
              {errors[w] && <p role="alert" className="mt-1.5 text-xs text-sev-severe">! {errors[w]}</p>}
            </div>
          ))}
          <p className="text-xs text-faint">Each period must be 6 to 60 days; longer periods combine more radar passes (one every 6 to 12 days) and give cleaner results. For a past flood, choose Custom dates: put the reference period in the dry weeks before it.</p>
        </fieldset>
      )}

      {kind === 'lifeline' && (
        <fieldset className="space-y-4">
          <legend className="mb-2 text-sm text-ivory/80">Flood extent</legend>
          <div className="grid grid-cols-2 gap-1" role="radiogroup" aria-label="Flood source">
            {[['detection', 'A detection I ran'], ['circle', 'A what-if circle']].map(([v, l]) => (
              <button type="button" key={v} role="radio" aria-checked={f.source === v} onClick={() => set('source', v)}
                className={`min-h-[44px] border px-2 text-sm ${f.source === v ? 'border-gold bg-gold/10 text-gold' : 'border-hair text-mute'}`}>{l}</button>
            ))}
          </div>
          {f.source === 'detection' ? (
            dets.loading ? <p className="text-sm text-mute">Loading your detections…</p>
              : dets.error ? <p role="alert" className="text-sm text-sev-severe">{dets.error.message} <button type="button" className="underline" onClick={dets.reload}>Retry</button></p>
                : dets.data?.items.length === 0 ? <p className="text-sm text-mute">You have no succeeded detections yet. Run a flood detection first, or use a circle.</p>
                  : <Select label="Detection" value={f.detectionId} onChange={(e) => set('detectionId', e.target.value)}>
                    <option value="">Choose a detection</option>
                    {dets.data?.items.map((d) => <option key={d.id} value={d.id}>{d.title} · {when(d.created_at)}</option>)}
                  </Select>
          ) : (
            <div className="space-y-2">
              <Field label="Radius (metres)" type="number" min="100" max="20000" step="100" value={f.radius} onChange={(e) => set('radius', e.target.value)} error={errors.radius} hint={`100 to 20,000 m around ${pins.center ? 'the point you placed' : 'the place centre'}. This is a what-if: the roads inside are treated as flooded.`} />
              <PinControl label="Circle centre" value={pins.center} active={pick === 'center'} onPick={() => onPick?.('center')} onClear={() => onClearPin?.('center')} fallback="Place centre" />
            </div>
          )}
          {errors.detectionId && <p role="alert" className="text-xs text-sev-severe">! {errors.detectionId}</p>}
          <PinControl label="Routes start at" value={pins.hub} active={pick === 'hub'} onPick={() => onPick?.('hub')} onClear={() => onClearPin?.('hub')} fallback="Nearest dry road to the place centre" />
          {errors.hub && <p role="alert" className="text-xs text-sev-severe">! {errors.hub}</p>}
          <div>
            <p className="mb-1.5 text-sm text-ivory/80">Facility types</p>
            <div className="flex flex-wrap gap-1.5">
              {FACILITIES.map(([v, l]) => {
                const on = f.types.includes(v)
                return <button type="button" key={v} aria-pressed={on} onClick={() => set('types', on ? f.types.filter((x) => x !== v) : [...f.types, v])}
                  className={`min-h-[40px] border px-3 text-sm ${on ? 'border-gold bg-gold/10 text-gold' : 'border-hair text-mute'}`}>{on ? '✓ ' : ''}{l}</button>
              })}
            </div>
            {errors.types && <p role="alert" className="mt-1.5 text-xs text-sev-severe">! {errors.types}</p>}
          </div>
        </fieldset>
      )}
      </div>
      <Button type="submit" loading={busy} disabled={!!blocker} aria-describedby={blocker ? 'run-blocker' : undefined} className="w-full">{busy ? (kind === 'lifeline' ? 'Downloading roads…' : 'Starting…') : `Run ${KIND_LABEL[kind].toLowerCase()}`}</Button>
      {blocker && <p id="run-blocker" className="text-center text-xs text-sev-moderate">{blocker}</p>}
      {errors.form && <p role="alert" className="text-sm text-sev-severe">{errors.form}</p>}
      <Usage />
    </form>
  )
}
