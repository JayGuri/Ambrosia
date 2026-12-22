import { useEffect, useRef, useState } from 'react'
import * as Cesium from 'cesium'
import 'cesium/Build/Cesium/Widgets/widgets.css'
import { analyses } from '../../api/endpoints'
import { LEVEL_HEX } from '../../lib/severity'

window.CESIUM_BASE_URL = '/cesium/'
const TOKEN = import.meta.env.VITE_CESIUM_TOKEN
const C = (hex, a = 1) => Cesium.Color.fromCssColorString(hex).withAlpha(a)
const STATUS_HEX = { accessible: '#5fa777', limited: '#e0be3c', cut_off: '#f05258' }

function baseLayer() {
  if (TOKEN) { Cesium.Ion.defaultAccessToken = TOKEN; return Cesium.ImageryLayer.fromWorldImagery() }
  // Keyless: CARTO dark basemap on OpenStreetMap data (attribution required, shown in the credit bar)
  return new Cesium.ImageryLayer(new Cesium.UrlTemplateImageryProvider({
    url: 'https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}.png',
    subdomains: ['a', 'b', 'c', 'd'], maximumLevel: 18,
    credit: new Cesium.Credit('© <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">OpenStreetMap</a> contributors © <a href="https://carto.com/attributions" target="_blank" rel="noreferrer">CARTO</a>', true),
  }))
}

// Frame b in the part of the globe the analysis panel leaves visible: the panel is a bottom sheet (about 62% of
// the height) on phones and a 400 px column on the left from md up. Grow the rectangle under the panel so the data
// lands in the clear area instead of behind it.
const rect = (b, pad = 0.25) => {
  let [w, s, e, n] = b
  const dx = (e - w) * pad, dy = (n - s) * pad
  w -= dx; e += dx; s -= dy; n += dy
  const W = window.innerWidth
  if (W < 768) s = n - (n - s) / 0.38
  else w = e - (e - w) * W / (W - 412)
  return Cesium.Rectangle.fromDegrees(w, s, e, n)
}

function sparkCanvas(days) {
  const c = document.createElement('canvas'); c.width = 112; c.height = 64
  const g = c.getContext('2d')
  g.fillStyle = 'rgba(7,9,14,.85)'; g.fillRect(0, 0, 112, 64); g.strokeStyle = 'rgba(242,209,109,.8)'; g.strokeRect(.5, .5, 111, 63)
  days.forEach((d, i) => { const h = Math.max(2, d.probability * 48); g.fillStyle = LEVEL_HEX[d.level] || '#888'; g.fillRect(8 + i * 14, 56 - h, 9, h) })
  return c
}

/** Declarative globe: props in, Cesium out. The viewer lives for the lifetime of the stage. */
export default function GlobeStage({ place, analysis, geo, vis, onError }) {
  const el = useRef(null)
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
    v.scene.globe.enableLighting = false
    v.scene.backgroundColor = Cesium.Color.fromCssColorString('#07090e')
    v.scene.skyAtmosphere.brightnessShift = -0.2
    v.camera.setView({ destination: Cesium.Cartesian3.fromDegrees(78, 22, 2.2e7) })
    // From md up the panel covers the left 412 px: turn the view so the globe sits centred in the clear area.
    const W = window.innerWidth, H = window.innerHeight
    if (W >= 768) v.camera.lookLeft(Math.atan(206 / (Math.max(W, H) / 2 / Math.tan(v.camera.frustum.fov / 2))))
    viewer.current = v
    setReady(true)
    return () => { v.destroy(); viewer.current = null }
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
    v.camera.flyTo({ destination: rect(place.bbox), duration: 1.6 })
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
    const addDs = (json, opts, tag, style) => Cesium.GeoJsonDataSource.load(json, { clampToGround: false, ...opts }).then((ds) => {
      if (!live || !viewer.current) return
      ds.entities.values.forEach((e) => { e.__tag = typeof tag === 'function' ? tag(e) : tag; style?.(e) })
      v.dataSources.add(ds); d.ds.push(ds); applyVis()
    }).catch(() => {})
    const prop = (e, k) => e.properties?.[k]?.getValue?.()

    if (analysis.kind === 'detection') {
      Cesium.SingleTileImageryProvider.fromUrl(analyses.fileUrl(analysis.id, r.overlay.file), { rectangle: Cesium.Rectangle.fromDegrees(...r.overlay.bbox) }).then((p) => {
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
      const statusById = new Map(r.facilities.map((f) => [String(f.id), f.status]))
      addDs(geo.layers, { stroke: C('#ffffff') }, (e) => prop(e, 'layer'), (e) => {
        const layer = prop(e, 'layer')
        if (layer === 'flood' && e.polygon) { e.polygon.material = C('#4fb8ff', 0.3); e.polygon.outline = false }
        else if (e.polyline) {
          e.polyline.width = layer === 'blocked_road' ? 5 : 4
          e.polyline.material = layer === 'blocked_road' ? C('#f05258')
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
        billboard: { image: sparkCanvas(r.days), pixelOffset: new Cesium.Cartesian2(0, -50), disableDepthTestDistance: Number.POSITIVE_INFINITY },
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
    if (bb && analysis.kind !== 'forecast') v.camera.flyTo({ destination: rect(bb), duration: 1.2 })
    return () => { live = false }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ready, analysis, geo])

  useEffect(() => { dyn.current.apply?.() }, [vis, ready])

  return <div ref={el} className="absolute inset-0" role="application" aria-label="3D globe" />
}
