import { useEffect, useRef, useState } from 'react'
import * as Cesium from 'cesium'
import 'cesium/Build/Cesium/Widgets/widgets.css'
import { analyses } from '../../api/endpoints'
import { LEVEL_HEX, LEVEL_LABEL, REOPEN_HEX, STATUS_HEX } from '../../lib/severity'
import { day, ordinal, signal } from '../../lib/format'

window.CESIUM_BASE_URL = '/cesium/'
const TOKEN = import.meta.env.VITE_CESIUM_TOKEN
// Camera flights honour 'reduce motion': the view jumps instead of flying.
const fly = (d) => (window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ? 0 : d)
const C = (hex, a = 1) => Cesium.Color.fromCssColorString(hex).withAlpha(a)

// Without a Cesium token: NASA imagery for the whole globe (public domain, stops at level 8), then OpenStreetMap's own
// tiles once zoomed in to about a district, dimmed to sit under the results. Neither needs a key; both need the credit.
// ponytail: OSM's volunteer servers are for light use. For a busy site set VITE_CESIUM_TOKEN or a paid tile host.
function addBasemap(v) {
  if (TOKEN) return
  v.imageryLayers.addImageryProvider(new Cesium.UrlTemplateImageryProvider({
    url: 'https://gibs.earthdata.nasa.gov/wmts/epsg3857/best/BlueMarble_ShadedRelief_Bathymetry/default/GoogleMapsCompatible_Level8/{z}/{y}/{x}.jpeg',
    maximumLevel: 8, credit: new Cesium.Credit('Imagery: NASA EOSDIS GIBS', true),
  }))
  const streets = new Cesium.ImageryLayer(new Cesium.UrlTemplateImageryProvider({
    url: 'https://tile.openstreetmap.org/{z}/{x}/{y}.png', maximumLevel: 19,
    credit: new Cesium.Credit('© <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">OpenStreetMap</a> contributors', true),
  }), { minimumTerrainLevel: 8, brightness: 0.42, saturation: 0.35, contrast: 1.15 })
  v.imageryLayers.add(streets)
}
function baseLayer() {
  if (!TOKEN) return false
  Cesium.Ion.defaultAccessToken = TOKEN
  return Cesium.ImageryLayer.fromWorldImagery()
}

// Frame b in the part of the globe the analysis panel leaves visible: the panel is a bottom sheet (about 42% of
// the height) on phones and a 400 px column on the left from md up. Grow the rectangle under the panel so the data
// lands in the clear area instead of behind it.
const rect = (b, pad = 0.25) => {
  let [w, s, e, n] = b
  const dx = (e - w) * pad, dy = (n - s) * pad
  w -= dx; e += dx; s -= dy; n += dy
  const W = window.innerWidth
  if (W < 768) s = n - (n - s) / 0.55 // the phone sheet opens at about 42% of the height
  else w = e - (e - w) * W / (W - 412)
  return Cesium.Rectangle.fromDegrees(w, s, e, n)
}

// The whole globe, centred and sized for the part of the screen the panel leaves clear (same areas as rect above).
const wholeGlobe = (v) => {
  const W = window.innerWidth, H = window.innerHeight, R = 6378137, phone = W < 768
  const right = phone ? 0 : 206, up = phone ? H * 0.21 : 0 // px from the screen centre to the clear area's centre
  const focal = Math.max(W, H) / 2 / Math.tan(v.camera.frustum.fov / 2) // Cesium's fov spans the longer side
  const radius = 0.44 * (phone ? Math.min(W, H * 0.58) : Math.min(W - 412, H))
  const height = Math.max(2.2e7, R / Math.sin(Math.atan(radius / focal)) - R)
  const destination = Cesium.Cartesian3.fromDegrees(78, 22, height)
  const add = (a, x, b, y) => Cesium.Cartesian3.add(Cesium.Cartesian3.multiplyByScalar(a, x, new Cesium.Cartesian3()), Cesium.Cartesian3.multiplyByScalar(b, y, new Cesium.Cartesian3()), new Cesium.Cartesian3())
  const frame = Cesium.Transforms.eastNorthUpToFixedFrame(destination)
  const axis = (i) => Cesium.Cartesian3.fromCartesian4(Cesium.Matrix4.getColumn(frame, i, new Cesium.Cartesian4()))
  const east = axis(0), north = axis(1), down = Cesium.Cartesian3.negate(axis(2), new Cesium.Cartesian3())
  const l = Math.atan(right / focal), d = Math.atan(up / focal) // turn away from the clear area so the globe moves into it
  const ahead = add(down, Math.cos(d), north, -Math.sin(d))
  return { destination, orientation: { direction: add(ahead, Math.cos(l), east, -Math.sin(l)), up: add(north, Math.cos(d), down, Math.sin(d)) } }
}

/** Declarative globe: props in, Cesium out. The viewer lives for the lifetime of the stage. */
const LEGEND = {
  detection: [['overlay', [['#4fb8ff', 'Newly flooded (radar)']]], ['polygons', [['#4fb8ff', 'Flood outlines', 'line']]]],
  risk: [['districts', ['severe', 'high', 'moderate', 'low', 'none'].map((l) => [LEVEL_HEX[l], l === 'none' ? 'Very low risk' : `${LEVEL_LABEL[l]} risk`])]],
  lifeline: [['flood', [['#4fb8ff', 'Flooded area (or what-if circle)']]], ['blocked_road', [['#f05258', 'Closed road', 'line']]], ['route_baseline', [['#a0aab8', 'Normal route', 'dash']]], ['route_crisis', [['#F2D16D', 'Route with roads closed', 'line']]], ['reopen', [[REOPEN_HEX, 'Reopen first', 'line']]],
    ['facility', [[STATUS_HEX.accessible, 'Reachable'], [STATUS_HEX.limited, 'Long detour'], [STATUS_HEX.cut_off, 'Cut off']]]],
  forecast: [['marker', ['severe', 'high', 'moderate', 'low', 'none'].map((l) => [LEVEL_HEX[l], l === 'none' ? 'No signal' : `${LEVEL_LABEL[l]} signal`])]],
}

function Swatch({ c, kind }) {
  if (kind === 'line') return <span aria-hidden className="inline-block h-0.5 w-4" style={{ background: c }} />
  if (kind === 'dash') return <span aria-hidden className="inline-block w-4 border-t-2 border-dashed" style={{ borderColor: c }} />
  return <span aria-hidden className="inline-block size-2.5 rounded-sm" style={{ background: c }} />
}

/** What a feature is, in words, for the hover/tap label. */
function describe(e, analysis) {
  const p = (k) => e.properties?.[k]?.getValue?.()
  const r = analysis?.result
  if (analysis?.kind === 'risk' && p('name')) {
    const row = r?.districts.find((x) => String(x.id) === String(p('id'))) || r?.districts.find((x) => x.name === p('name'))
    return row ? `${row.name}: risk ${Math.round(row.score)} of 100 (${row.level})` : p('name')
  }
  const layer = p('layer')
  if (layer === 'facility') return `${p('name') || 'Unnamed facility'} · ${{ accessible: 'reachable', limited: 'long detour', cut_off: 'cut off' }[p('status')] || p('status')}`
  if (layer === 'hub') return 'Routes start here'
  if (layer === 'flood') return analysis?.params?.flood?.source === 'circle' ? 'Scenario circle (treated as flooded)' : 'Flood area'
  if (layer === 'reopen') return `Reopen ${ordinal(p('rank'))}: ${p('name')}`
  if (layer === 'blocked_road') return 'Road closed by the flood'
  if (analysis?.kind === 'detection' && e.polygon) return 'Newly flooded land'
  if (e.__pin) return e.__pin
  return null
}

export default function GlobeStage({ place, analysis, geo, vis, onError, focus, pick, onPickPoint, pins, circle }) {
  const el = useRef(null)
  const [tip, setTip] = useState(null)
  const [loading, setLoading] = useState(0)
  const [tiles, setTiles] = useState(0)
  const [credits, setCredits] = useState(false)
  const pickRef = useRef(pick)
  pickRef.current = pick
  const pickCb = useRef(onPickPoint)
  pickCb.current = onPickPoint
  const anRef = useRef(analysis)
  anRef.current = analysis
  const viewer = useRef(null)
  const dyn = useRef({ ds: [], layers: [], ents: [] })
  const boundaryDs = useRef(null)
  const [ready, setReady] = useState(false)

  useEffect(() => {
    let v
    try {
      v = new Cesium.Viewer(el.current, {
        baseLayer: baseLayer(), baseLayerPicker: false, geocoder: false, homeButton: false, sceneModePicker: false,
        navigationHelpButton: false, animation: false, timeline: false, fullscreenButton: false, infoBox: false,
        selectionIndicator: false, requestRenderMode: false,
      })
    } catch (e) { onError?.(e); return }
    addBasemap(v)
    v.scene.globe.enableLighting = false
    v.scene.backgroundColor = Cesium.Color.fromCssColorString('#07090e')
    v.scene.skyAtmosphere.brightnessShift = -0.2
    v.camera.setView(wholeGlobe(v))
    v.bottomContainer.style.display = 'none' // credits sit behind the "Map credits" button below
    const offTiles = v.scene.globe.tileLoadProgressEvent.addEventListener((n) => setTiles(n))
    const h = new Cesium.ScreenSpaceEventHandler(v.scene.canvas)
    const at = (pos) => {
      const picked = v.scene.pick(pos)
      const label = picked?.id ? describe(picked.id, anRef.current) : null
      setTip(label ? { label, x: pos.x, y: pos.y } : null)
    }
    h.setInputAction((m) => { if (!pickRef.current) at(m.endPosition) }, Cesium.ScreenSpaceEventType.MOUSE_MOVE)
    h.setInputAction((m) => {
      if (pickRef.current) {
        const c = v.camera.pickEllipsoid(m.position, v.scene.globe.ellipsoid)
        if (!c) return
        const g = Cesium.Cartographic.fromCartesian(c)
        pickCb.current?.(pickRef.current, { lat: +Cesium.Math.toDegrees(g.latitude).toFixed(6), lon: +Cesium.Math.toDegrees(g.longitude).toFixed(6) })
      } else at(m.position) // tap shows the name on touch screens
    }, Cesium.ScreenSpaceEventType.LEFT_CLICK)
    viewer.current = v
    setReady(true)
    return () => { offTiles(); h.destroy(); v.destroy(); viewer.current = null }
  }, [onError])

  // place boundary + camera
  useEffect(() => {
    const v = viewer.current; if (!ready || !v || !place) return
    let live = true
    if (boundaryDs.current) { v.dataSources.remove(boundaryDs.current, true); boundaryDs.current = null }
    if (place.boundary) {
      Cesium.GeoJsonDataSource.load({ type: 'Feature', properties: {}, geometry: place.boundary }, { stroke: C('#F2D16D'), fill: C('#F2D16D', 0.07), strokeWidth: 3, clampToGround: false })
        .then((ds) => { if (!live || !viewer.current) return; boundaryDs.current = ds; v.dataSources.add(ds) }).catch(() => {})
    }
    v.camera.flyTo({ destination: rect(place.bbox), duration: fly(1.6) })
    return () => { live = false }
  }, [ready, place])

  // result layers
  useEffect(() => {
    const v = viewer.current; if (!ready || !v) return
    const d = dyn.current
    d.ds.forEach((x) => v.dataSources.remove(x, true)); d.layers.forEach((l) => v.imageryLayers.remove(l, true)); d.ents.forEach((e) => v.entities.remove(e))
    d.ds = []; d.layers = []; d.ents = []
    const r = analysis?.status === 'succeeded' ? analysis.result : null
    if (!r) return
    let live = true
    const track = (pr) => { setLoading((n) => n + 1); return pr.finally(() => setLoading((n) => Math.max(0, n - 1))) }
    const addDs = (json, opts, tag, style) => track(Cesium.GeoJsonDataSource.load(json, { clampToGround: false, ...opts })).then((ds) => {
      if (!live || !viewer.current) return
      ds.entities.values.forEach((e) => { e.__tag = typeof tag === 'function' ? tag(e) : tag; style?.(e) })
      v.dataSources.add(ds); d.ds.push(ds); applyVis()
    }).catch(() => {})
    const prop = (e, k) => e.properties?.[k]?.getValue?.()

    if (analysis.kind === 'detection') {
      track(Cesium.SingleTileImageryProvider.fromUrl(analyses.fileUrl(analysis.id, r.overlay.file), { rectangle: Cesium.Rectangle.fromDegrees(...r.overlay.bbox) })).then((p) => {
        if (!live || !viewer.current) return
        const layer = new Cesium.ImageryLayer(p)
        layer.__tag = 'overlay'; v.imageryLayers.add(layer); d.layers.push(layer); applyVis()
      }).catch(() => {})
      if (geo?.flood) addDs(geo.flood, { stroke: C('#4fb8ff'), fill: C('#4fb8ff', 0.35), strokeWidth: 2 }, 'polygons')
    }
    if (analysis.kind === 'risk' && geo?.districts) {
      const byKey = new Map(r.districts.flatMap((x) => [[String(x.id), x], [x.name, x]]))
      addDs(geo.districts, { stroke: C('#ffffff', 0.7), strokeWidth: 1.5 }, 'districts', (e) => {
        const row = byKey.get(String(prop(e, 'id'))) || byKey.get(prop(e, 'name')); const lvl = row?.level || prop(e, 'level') || 'none'
        if (e.polygon) { e.polygon.material = C(LEVEL_HEX[lvl], 0.5); e.polygon.outlineColor = C('#ffffff', 0.7) }
      })
    }
    if (analysis.kind === 'lifeline' && geo?.layers) {
      // Lifted a little so the stretches to reopen lie over the closed roads they are part of, whatever loads first.
      const lift = (xs) => xs.map((x) => { const g = Cesium.Cartographic.fromCartesian(x); return Cesium.Cartesian3.fromRadians(g.longitude, g.latitude, 25) })
      for (const s of r.reopen || []) {
        const e = v.entities.add({
          position: Cesium.Cartesian3.fromDegrees(s.lon, s.lat, 25),
          label: { text: `${s.rank}`, font: 'bold 14px DM Sans', fillColor: C('#07090e'), showBackground: true, backgroundColor: C(REOPEN_HEX), backgroundPadding: new Cesium.Cartesian2(8, 5), disableDepthTestDistance: Number.POSITIVE_INFINITY },
        })
        e.__tag = 'reopen'; e.__pin = `Reopen ${ordinal(s.rank)}: ${s.roads.join(', ')}`; d.ents.push(e)
      }
      const statusById = new Map(r.facilities.map((f) => [String(f.id), f.status]))
      addDs(geo.layers, { stroke: C('#ffffff') }, (e) => prop(e, 'layer'), (e) => {
        const layer = prop(e, 'layer')
        if (layer === 'flood' && e.polygon) { e.polygon.material = C('#4fb8ff', 0.3); e.polygon.outline = false }
        else if (e.polyline) {
          if (layer === 'reopen') e.polyline.positions = lift(e.polyline.positions.getValue(Cesium.JulianDate.now()))
          e.polyline.width = layer === 'reopen' ? 9 : layer === 'blocked_road' ? 5 : 4
          e.polyline.material = layer === 'reopen' ? C(REOPEN_HEX) : layer === 'blocked_road' ? C('#f05258')
            : layer === 'route_baseline' ? new Cesium.PolylineDashMaterialProperty({ color: C('#a0aab8'), dashLength: 14 }) : C('#F2D16D')
        } else if (layer === 'hub') {
          e.billboard = undefined
          e.point = { pixelSize: 16, color: C('#07090e'), outlineColor: C('#F2D16D'), outlineWidth: 4, disableDepthTestDistance: Number.POSITIVE_INFINITY }
          e.label = { text: 'Routes start here', font: '12px DM Sans', fillColor: C('#F2D16D'), pixelOffset: new Cesium.Cartesian2(0, -22), showBackground: true, backgroundColor: C('#07090e', 0.85), scale: 0.9, disableDepthTestDistance: Number.POSITIVE_INFINITY }
        } else if (layer === 'facility') {
          const st = prop(e, 'status') || statusById.get(String(prop(e, 'id'))) || 'limited'
          e.billboard = undefined
          e.point = { pixelSize: 13, color: C(STATUS_HEX[st]), outlineColor: C('#07090e'), outlineWidth: 3, disableDepthTestDistance: Number.POSITIVE_INFINITY }
          // Names only once zoomed in near street level: dozens of facility labels at district scale overlap into noise.
          e.label = { text: `${st === 'cut_off' ? '✕' : st === 'limited' ? '!' : '✓'} ${prop(e, 'name') || ''}`, font: '12px DM Sans', fillColor: C('#F0EADC'), pixelOffset: new Cesium.Cartesian2(0, -20), showBackground: true, backgroundColor: C('#07090e', 0.8), scale: 0.9, distanceDisplayCondition: new Cesium.DistanceDisplayCondition(0, 4500), disableDepthTestDistance: Number.POSITIVE_INFINITY }
        }
      })
    }
    if (analysis.kind === 'forecast') {
      const e = v.entities.add({
        position: Cesium.Cartesian3.fromDegrees(analysis.place.lon, analysis.place.lat),
        point: { pixelSize: 12, color: C(LEVEL_HEX[r.peak.level]), outlineColor: C('#07090e'), outlineWidth: 3, disableDepthTestDistance: Number.POSITIVE_INFINITY },
        // Readable at any zoom; the day-by-day bars are in the panel.
        label: { text: `Highest flood signal ${signal(r.peak.probability)}, ${day(r.peak.date)}`, font: '13px DM Sans', fillColor: C('#F0EADC'), showBackground: true, backgroundColor: C('#07090e', 0.9), backgroundPadding: new Cesium.Cartesian2(8, 5), pixelOffset: new Cesium.Cartesian2(0, -26), disableDepthTestDistance: Number.POSITIVE_INFINITY },
      })
      e.__tag = 'marker'; d.ents.push(e)
    }
    function applyVis() {
      d.ds.forEach((ds) => ds.entities.values.forEach((e) => { if (e.__tag) e.show = vis[e.__tag] !== false }))
      d.layers.forEach((l) => { l.show = vis[l.__tag] !== false })
      d.ents.forEach((e) => { e.show = vis[e.__tag] !== false })
    }
    d.apply = applyVis
    // fly to the analysis area
    const bb = analysis.place?.bbox
    if (bb && analysis.kind !== 'forecast') v.camera.flyTo({ destination: rect(bb), duration: fly(1.2) })
    return () => { live = false }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ready, analysis, geo])

  useEffect(() => { dyn.current.apply?.() }, [vis, ready])

  // A facility picked in the panel: about 1 km around it, close enough for its name label to show.
  useEffect(() => {
    if (ready && focus) viewer.current?.camera.flyTo({ destination: rect([focus.lon - 0.005, focus.lat - 0.005, focus.lon + 0.005, focus.lat + 0.005]), duration: fly(1) })
  }, [ready, focus])

  // Pins the user placed (circle centre, route start) and the circle that will be treated as flooded.
  useEffect(() => {
    const v = viewer.current; if (!ready || !v) return
    const ents = []
    const pin = (p, label, color) => { if (!p) return; const e = v.entities.add({ position: Cesium.Cartesian3.fromDegrees(p.lon, p.lat), point: { pixelSize: 14, color: C(color), outlineColor: C('#07090e'), outlineWidth: 3, disableDepthTestDistance: Number.POSITIVE_INFINITY }, label: { text: label, font: '12px DM Sans', fillColor: C('#F0EADC'), pixelOffset: new Cesium.Cartesian2(0, -22), showBackground: true, backgroundColor: C('#07090e', 0.85), scale: 0.9, disableDepthTestDistance: Number.POSITIVE_INFINITY } }); e.__pin = label; ents.push(e) }
    if (circle) ents.push(v.entities.add({ position: Cesium.Cartesian3.fromDegrees(circle.lon, circle.lat), ellipse: { semiMajorAxis: circle.radius, semiMinorAxis: circle.radius, material: C('#4fb8ff', 0.25), outline: true, outlineColor: C('#4fb8ff'), height: 0 } }))
    pin(pins?.center, 'Flood circle centre', '#4fb8ff')
    pin(pins?.hub, 'Routes start here', '#F2D16D')
    return () => ents.forEach((e) => v.entities.remove(e))
  }, [ready, pins?.center, pins?.hub, circle?.lat, circle?.lon, circle?.radius]) // eslint-disable-line react-hooks/exhaustive-deps

  const zoom = (f) => { const v = viewer.current; if (!v) return; const hgt = v.camera.positionCartographic.height; f > 0 ? v.camera.zoomIn(hgt * 0.45) : v.camera.zoomOut(hgt * 0.8) }
  const home = () => { const v = viewer.current; if (v) v.camera.flyTo({ ...wholeGlobe(v), duration: fly(1.2) }) }
  const target = analysis?.place?.bbox || place?.bbox
  const toTarget = () => target && viewer.current?.camera.flyTo({ destination: rect(target), duration: fly(1.2) })
  const toggleCredits = () => {
    const b = viewer.current?.bottomContainer; if (!b) return
    b.style.display = credits ? 'none' : ''
    Object.assign(b.style, window.innerWidth < 768 ? { top: '44px', bottom: 'auto' } : { top: '', bottom: '' }) // the sheet covers the bottom on phones
    setCredits(!credits)
  }
  const legend = analysis?.status === 'succeeded' ? (LEGEND[analysis.kind] || []).filter(([k]) => vis?.[k] !== false) : []
  const ctl = 'grid size-10 place-items-center border border-hair bg-ink/85 text-ivory backdrop-blur hover:bg-ink-3 focus-visible:outline-gold'
  return (
    <div className="absolute inset-0">
      <div ref={el} className={`absolute inset-0 ${pick ? '[&_canvas]:cursor-crosshair' : ''}`} role="application" aria-label="3D globe" onMouseLeave={() => setTip(null)} />
      {tip && <div role="tooltip" className="pointer-events-none absolute z-[5] max-w-[260px] -translate-x-1/2 -translate-y-[130%] rounded-sm border border-hair bg-ink/95 px-2 py-1 text-xs text-ivory" style={{ left: tip.x, top: tip.y }}>{tip.label}</div>}
      {pick && <p role="status" className="absolute left-1/2 top-3 z-[5] -translate-x-1/2 border border-gold/50 bg-ink/90 px-3 py-2 text-sm text-gold">Click the globe to place the {pick === 'center' ? 'flood circle centre' : 'route start'}. Press Esc to cancel.</p>}
      <div className="absolute right-3 top-3 z-[5] flex flex-col gap-1" role="group" aria-label="Globe controls">
        <button type="button" className={ctl} aria-label="Zoom in" title="Zoom in" onClick={() => zoom(1)}>+</button>
        <button type="button" className={ctl} aria-label="Zoom out" title="Zoom out" onClick={() => zoom(-1)}>−</button>
        {target && <button type="button" className={ctl} aria-label="Zoom to the place" title="Zoom to the place" onClick={toTarget}>◎</button>}
        <button type="button" className={ctl} aria-label="Reset view to the whole globe" title="Whole globe" onClick={home}>⌂</button>
      </div>
      {(loading > 0 || tiles > 20) && <p role="status" className="absolute right-16 top-4 z-[5] bg-ink/85 px-2 py-1 text-xs text-mute">{loading > 0 ? 'Loading result layers…' : 'Loading map…'}</p>}
      <div className="absolute bottom-3 right-3 z-[5] hidden max-w-[240px] flex-col items-end gap-2 md:flex">
        {legend.length > 0 && (
          <div className="border border-hair bg-ink/85 p-3 text-xs backdrop-blur" aria-label="Map legend">
            <ul className="space-y-1">{legend.flatMap(([, items]) => items).map(([c, l, kind]) => <li key={l} className="flex items-center gap-2"><Swatch c={c} kind={kind} />{l}</li>)}</ul>
            <p className="mt-2 text-[11px] leading-snug text-faint">Basemap shows today’s map or imagery, not the analysis period.</p>
          </div>
        )}
        <button type="button" className="bg-ink/85 px-2 py-1 text-[11px] text-mute underline hover:text-ivory" aria-expanded={credits} onClick={toggleCredits}>{credits ? 'Hide map credits' : 'Map credits'}</button>
      </div>
      <button type="button" className="absolute left-3 top-3 z-[5] bg-ink/80 px-2 py-1 text-[11px] text-faint underline md:hidden" aria-expanded={credits} onClick={toggleCredits}>{credits ? 'Hide map credits' : 'Map credits'}</button>
    </div>
  )
}
