import { lazy, Suspense, useCallback, useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { analyses } from '../../api/endpoints'
import { useQuery } from '../../lib/useQuery'
import { Button, EmptyState, ErrorState, LevelBadge, Skeleton, onTabKeys } from '../../components/ui'
import { KIND_LABEL, when } from '../../lib/format'
import PlaceSearch from './PlaceSearch'
import ToolForm from './ToolForms'
import ResultPanel from './ResultPanel'
import { useJob } from './useJob'
import { toast } from '../../app/toast'
import { useSession } from '../../app/session'
import Boundary from '../../components/Boundary'

const GlobeStage = lazy(() => import('./GlobeStage'))
// A deep-linked analysis carries its place; keep it (with its outline) when chaining into a new analysis.
export function placeFromAnalysis(a) {
  if (!a?.place) return null
  const p = a.params?.place || {}
  return { ...a.place, display_name: a.place.name, ...(p.boundary ? { boundary: p.boundary } : {}) }
}

const GEO_FILE = { detection: ['flood', 'flood.geojson'], risk: ['districts', 'districts.geojson'], lifeline: ['layers', 'lifeline.geojson'] }

function Recent({ onOpen, version }) {
  const q = useQuery(() => analyses.list({ limit: 8 }), [version])
  if (q.loading) return <div className="space-y-2">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-14" />)}</div>
  if (q.error) return <ErrorState error={q.error} onRetry={q.reload} title="Could not load recent analyses" />
  if (!q.data.items.length) return <EmptyState title="Nothing yet">Pick a place and run your first analysis. Results appear here.</EmptyState>
  return (
    <ul className="space-y-1.5">
      {q.data.items.map((x) => (
        <li key={x.id}>
          <button onClick={() => onOpen(x.id)} className="flex min-h-[52px] w-full items-center justify-between gap-3 border border-hair px-3 py-2 text-left hover:bg-white/5">
            <span className="min-w-0"><span className="block truncate text-sm">{x.title}</span><span className="label">{KIND_LABEL[x.kind]} · {x.status === 'succeeded' ? when(x.created_at) : x.status === 'cancelled' ? 'cancelled' : x.status}</span></span>
            {x.level && <LevelBadge level={x.level} />}
          </button>
        </li>
      ))}
    </ul>
  )
}

export default function Workspace() {
  const [sp, setSp] = useSearchParams()
  const id = sp.get('a')
  const job = useJob(id)
  const [place, setPlace] = useState(null)
  const [tab, setTab] = useState('new')
  const [vis, setVis] = useState({})
  const [geo, setGeo] = useState({})
  const [focus, setFocus] = useState(null) // a facility picked in the panel, for the globe to fly to
  const [geoState, setGeoState] = useState({ error: null })
  const [globeError, setGlobeError] = useState(null)
  // Phone bottom sheet: 'min' (search only), 'half' (default, globe still visible) or 'full'. Desktop ignores it.
  const [sheetSize, setSheetSize] = useState('half')
  const setSheet = (open) => setSheetSize((x) => (open ? (x === 'min' ? 'half' : x) : 'min'))
  const [preset, setPreset] = useState(null)
  // The landing page's "Try this run": the same place and periods as the example shown there.
  useEffect(() => {
    if (sp.get('example') !== 'larkana-2022') return
    setPlace({ name: 'Larkana District', bbox: [67.944933, 27.12951, 68.496765, 27.936363], lat: 27.532936, lon: 68.220849 })
    setPreset({ kind: 'detection', pre: { start: '2022-06-01', end: '2022-06-30' }, post: { start: '2022-08-25', end: '2022-09-10' } })
    setSp({}, { replace: true })
  }, [sp, setSp])
  const [recentVersion, setRecentVersion] = useState(0)
  const [pick, setPick] = useState(null) // 'center' | 'hub' while the user is placing a pin on the globe
  const [pins, setPins] = useState({ center: null, hub: null })
  const [circle, setCircle] = useState(null) // the lifeline circle to preview, from the form
  useEffect(() => { setPins({ center: null, hub: null }); setPick(null) }, [place])
  useEffect(() => { if (!pick) return; const k = (e) => e.key === 'Escape' && setPick(null); window.addEventListener('keydown', k); return () => window.removeEventListener('keydown', k) }, [pick])
  const a = job.analysis

  useEffect(() => { document.title = 'Workspace · Ambrosia' }, [])
  // Fetch geo files once an analysis has succeeded.
  useEffect(() => {
    setGeo({}); setGeoState({ error: null })
    if (!a || a.status !== 'succeeded' || !GEO_FILE[a.kind]) return
    const [key, file] = GEO_FILE[a.kind]
    let dead = false
    analyses.json(a.id, file).then((j) => !dead && setGeo({ [key]: j }), (e) => !dead && setGeoState({ error: e }))
    return () => { dead = true }
  }, [a?.id, a?.status]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { setVis({}) }, [a?.id])
  const done = a && ['succeeded', 'failed', 'cancelled'].includes(a.status)
  useEffect(() => { if (done) { setRecentVersion((v) => v + 1); useSession.getState().refresh() } }, [done, a?.id])
  useEffect(() => { if (a?.status === 'failed') toast(a.error?.message || 'Analysis failed', 'error'); if (a?.status === 'succeeded') toast('Analysis complete', 'success') }, [a?.status]) // eslint-disable-line react-hooks/exhaustive-deps

  const open = useCallback((x) => { setSp({ a: x }); setSheet(true) }, [setSp])
  const onNew = () => setSp({})
  const globePlace = place || (a?.place?.bbox ? { ...a.place, bbox: a.place.bbox } : null)

  return (
    <div className="absolute inset-0 overflow-hidden bg-ink">
      {globeError ? (
        <div className="grid h-full place-items-center p-8"><ErrorState title="The 3D globe is unavailable" error={{ message: 'This browser could not start WebGL. You can still run analyses and read reports; the results panel works without the globe.' }} /></div>
      ) : (
        <Boundary fallback={(e) => <div className="grid h-full place-items-center p-8"><ErrorState title="The 3D globe stopped working" error={{ message: `The globe hit a problem (${e?.message || e?.name || 'unknown'}). Results are still available in the panel; reload to retry.` }} /></div>}>
        <Suspense fallback={<div className="grid h-full place-items-center text-mute" role="status"><span className="label">Loading globe…</span></div>}>
          <GlobeStage place={place} analysis={a} geo={geo} vis={vis} onError={setGlobeError} focus={focus} pick={id ? null : pick} pins={id ? null : pins} circle={id ? null : circle}
            onPickPoint={(k, p) => { setPins((x) => ({ ...x, [k]: p })); setPick(null); setSheet(true) }} />
        </Suspense>
        </Boundary>
      )}
      <aside aria-label="Analysis panel"
        className={`panel absolute inset-x-0 bottom-0 z-10 flex flex-col rounded-t-lg md:inset-y-3 md:left-3 md:right-auto md:w-[400px] md:rounded-sm ${{ min: 'max-h-[76px]', half: 'max-h-[42dvh]', full: 'max-h-[88dvh]' }[sheetSize]} transition-[max-height] duration-200 md:max-h-none`}>
        <div className="flex shrink-0 items-center justify-center gap-2 pt-1 md:hidden">
          <button className="grid h-8 w-16 place-items-center" aria-label={sheetSize === 'full' ? 'Shrink panel' : 'Expand panel'} aria-expanded={sheetSize !== 'min'} onClick={() => setSheetSize((x) => (x === 'full' ? 'half' : 'full'))}><span aria-hidden className="h-1.5 w-12 rounded-full bg-white/25" /></button>
          {sheetSize !== 'min' && <button className="absolute right-3 top-1 px-2 py-1 text-xs text-mute" onClick={() => setSheetSize('min')}>Show map</button>}
        </div>
        <div className="shrink-0 p-4 pb-3"><PlaceSearch value={globePlace} onPick={(p) => { setPlace(p); setSheet(true) }} /></div>
        <div className="scroll-y min-h-0 flex-1 px-4 pb-5">
          {id ? (
            <ResultPanel job={job} geoState={geoState} vis={vis} setVis={setVis} onNew={onNew} onFocus={(f) => { setFocus({ lat: f.lat, lon: f.lon }); if (sheetSize === 'full') setSheetSize('half') }}
              onLifeline={(did) => { if (!place) setPlace(placeFromAnalysis(a)); setSp({}); setPreset({ kind: 'lifeline', detectionId: did }); setTab('new') }} />
          ) : (
            <>
              <div role="tablist" aria-label="Workspace" onKeyDown={onTabKeys} className="mb-4 flex gap-5 border-b border-hair">
                {[['new', 'New analysis'], ['recent', 'Recent']].map(([k, l]) => (
                  <button key={k} role="tab" id={`ws-${k}`} aria-controls="ws-panel" tabIndex={tab === k ? 0 : -1} aria-selected={tab === k} onClick={() => setTab(k)} className={`min-h-[40px] border-b-2 text-sm ${tab === k ? 'border-gold text-gold' : 'border-transparent text-mute'}`}>{l}</button>
                ))}
              </div>
              <div id="ws-panel" role="tabpanel" aria-labelledby={`ws-${tab}`}>
              {tab === 'new' ? <ToolForm place={place || (a ? globePlace : null)} initial={preset} onSubmitted={(x) => { setCircle(null); open(x.id) }} pins={pins} pick={pick} onPick={(k) => { setPick(k); if (window.innerWidth < 768) setSheet(false) }} onClearPin={(k) => setPins((x) => ({ ...x, [k]: null }))} onCircle={setCircle} /> : <Recent onOpen={open} version={recentVersion} />}
              {tab === 'new' && !place && <p className="mt-3 text-xs text-faint">Search above to choose where to analyse.</p>}
              </div>
            </>
          )}
        </div>
      </aside>
    </div>
  )
}
