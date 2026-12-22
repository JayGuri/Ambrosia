import { useMemo } from 'react'
import { useQuery } from '../../lib/useQuery'
import { Skeleton } from '../../components/ui'
import { mapLegend, mapStyle } from './runInfo'

const W = 864, MAX_H = 560, MIN_H = 300
const mx = (lon) => (lon + 180) / 360
const my = (lat) => (1 - Math.asinh(Math.tan((lat * Math.PI) / 180)) / Math.PI) / 2

/** Fit a [w, s, e, n] box into the frame: Web Mercator projection, frame height and the basemap tiles behind it. */
export function frame([w, s, e, n]) {
  const bw = Math.max(mx(e) - mx(w), 1e-7), bh = Math.max(my(s) - my(n), 1e-7)
  const world = Math.min((W * 0.92) / bw, (MAX_H * 0.92) / bh) // px for the whole world at this scale
  const h = Math.round(Math.min(MAX_H, Math.max(MIN_H, (bh * world) / 0.92)))
  const x0 = ((mx(w) + mx(e)) / 2) * world - W / 2, y0 = ((my(s) + my(n)) / 2) * world - h / 2
  const z = Math.max(0, Math.min(19, Math.ceil(Math.log2(world / 256)))), size = world / 2 ** z
  const tiles = []
  for (let x = Math.floor(x0 / size); x * size < x0 + W; x++) {
    for (let y = Math.max(0, Math.floor(y0 / size)); y < 2 ** z && y * size < y0 + h; y++) {
      const tx = ((x % 2 ** z) + 2 ** z) % 2 ** z
      tiles.push({ key: `${z}/${x}/${y}`, href: `https://tile.openstreetmap.org/${z}/${tx}/${y}.png`, x: x * size - x0, y: y * size - y0, size })
    }
  }
  return { h, tiles, project: ([lon, lat]) => [mx(lon) * world - x0, my(lat) * world - y0] }
}

const line = (pts, project) => pts.map((p, i) => { const [x, y] = project(p); return `${i ? 'L' : 'M'}${x.toFixed(1)} ${y.toFixed(1)}` }).join('')
function path(g, project) {
  if (g.type === 'LineString') return line(g.coordinates, project)
  if (g.type === 'MultiLineString') return g.coordinates.map((l) => line(l, project)).join('')
  if (g.type === 'Polygon') return g.coordinates.map((r) => `${line(r, project)}Z`).join('')
  if (g.type === 'MultiPolygon') return g.coordinates.flat().map((r) => `${line(r, project)}Z`).join('')
  return ''
}

/** The result drawn over a street map, so a report can be read without the globe. */
export default function ReportMap({ a, url }) {
  const q = useQuery(() => fetch(url, { credentials: 'same-origin' }).then((r) => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json() }), [url])
  const view = useMemo(() => frame(a.place.bbox), [a.place.bbox])
  const shapes = useMemo(() => (q.data?.features || [])
    .map((f) => ({ g: f.geometry, s: mapStyle(a.kind, f.properties) })).filter((x) => x.g && x.s).sort((x, y) => x.s.z - y.s.z), [q.data, a.kind])
  if (q.loading && !q.data) return <Skeleton className="h-80" />
  if (q.error) return <p role="alert" className="border border-hair p-4 text-sm text-mute">The map could not load. The figures below are complete. <button type="button" className="text-gold underline" onClick={q.reload}>Try again</button></p>
  return (
    <figure>
      <svg viewBox={`0 0 ${W} ${view.h}`} className="block w-full border border-hair bg-ink-3" role="img" aria-label={`Map of the result for ${a.place.name}`}>
        {/* OpenStreetMap's light tiles, turned dark so the result stands out */}
        <g style={{ filter: 'invert(1) hue-rotate(180deg) saturate(0.35) brightness(0.75)' }}>{view.tiles.map((t) => <image key={t.key} href={t.href} x={t.x} y={t.y} width={t.size + 0.5} height={t.size + 0.5} />)}</g>
        {shapes.map(({ g, s }, i) => {
          const title = s.label && <title>{s.label}</title>
          if (g.type === 'Point') { const [x, y] = view.project(g.coordinates); return <circle key={i} cx={x} cy={y} r={5.5} fill={s.fill} stroke={s.stroke} strokeWidth={s.strokeWidth}>{title}</circle> }
          return <path key={i} d={path(g, view.project)} fill={s.fill || 'none'} fillOpacity={s.fillOpacity} fillRule="evenodd" stroke={s.stroke} strokeWidth={s.strokeWidth} strokeDasharray={s.dash} strokeLinejoin="round">{title}</path>
        })}
      </svg>
      <figcaption className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-mute">
        {mapLegend(a.kind).map(([c, l]) => <span key={l} className="inline-flex items-center gap-1.5"><span aria-hidden="true" className="size-2.5 rounded-sm" style={{ background: c }} />{l}</span>)}
        <span className="ml-auto text-faint">North up. Basemap © <a className="underline" href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">OpenStreetMap</a> contributors, today’s map.</span>
      </figcaption>
    </figure>
  )
}
