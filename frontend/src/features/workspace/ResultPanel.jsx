import { useEffect, useRef, useState } from 'react'
import { AnalysisError, Button, ErrorState, LevelBadge, LinkButton, Skeleton, Stat } from '../../components/ui'
import Briefing from '../../components/Briefing'
import Sparkline from '../../components/Sparkline'
import { KIND_LABEL, fmt, signal, day } from '../../lib/format'
import { periodLine, reopenNames, reopenNote, reopenRoads } from '../report/runInfo'
import { REOPEN_HEX, STATUS_HEX } from '../../lib/severity'
import { LIMITS_KM2, bboxKm2 } from './ToolForms'

export const LAYERS = {
  detection: [['overlay', 'Radar flood overlay'], ['polygons', 'Flood polygons']],
  risk: [['districts', 'District risk']],
  lifeline: [['flood', 'Flood extent'], ['blocked_road', 'Blocked roads'], ['route_baseline', 'Normal routes'], ['route_crisis', 'Crisis routes'], ['reopen', 'Roads to reopen first'], ['facility', 'Facilities']],
  forecast: [['marker', 'Forecast marker']],
}

// Measured on real runs; detection depends on how many radar passes it combines and how fast the provider is.
const TYPICAL = { detection: 'usually 2 to 6 minutes', risk: 'usually under a minute', lifeline: 'usually under a minute', forecast: 'usually about 10 seconds' }
export const mmss = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`

function useNow(on) {
  const [now, setNow] = useState(Date.now())
  useEffect(() => { if (!on) return; const t = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(t) }, [on])
  return now
}

const DROP = { weak: 'Weak', moderate: 'Moderate', strong: 'Strong', shallow: 'Weak', deep: 'Strong' }

export function JobProgress({ a, onRetry, onCancel, reconnecting, lastOk }) {
  const running = a.status === 'queued' || a.status === 'running'
  const now = useNow(running)
  const [cancelling, setCancelling] = useState(false)
  const p = Math.round((a.progress || 0) * 100)
  if (a.status === 'failed') return <ErrorState title={`${KIND_LABEL[a.kind]} failed`} error={{ message: a.error?.message || 'The analysis failed.' }} onRetry={onRetry} />
  if (a.status === 'cancelled') return (
    <div className="space-y-3 border border-hair p-4"><p className="label">Cancelled</p><p className="text-sm text-mute">This analysis was stopped before it finished.</p><Button variant="ghost" onClick={onRetry}>Start a new analysis</Button></div>
  )
  const since = Date.parse(a.started_at || a.created_at)
  const elapsed = Number.isFinite(since) ? Math.max(0, (now - since) / 1000) : null
  return (
    <div className="space-y-3">
      <div role="status" aria-live="polite" className="space-y-3">
        <p className="label">{a.status === 'queued' ? 'Waiting for a free worker' : 'Running'}{elapsed != null && <span className="ml-2 font-mono normal-case tracking-normal text-faint">{mmss(elapsed)}</span>}</p>
        <p className="text-sm">{a.stage && a.stage !== 'Queued' ? a.stage : 'Waiting to start'}</p>
      </div>
      <div role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={p} aria-label="Analysis progress" className="h-1.5 w-full bg-white/10">
        <div className="h-full bg-gold transition-[width] duration-500" style={{ width: `${p}%` }} />
      </div>
      <p className="font-mono text-xs text-faint">{p}% · {TYPICAL[a.kind]}</p>
      {reconnecting && <p role="alert" className="text-xs text-sev-moderate">Connection lost. Reconnecting{lastOk ? `… last update ${mmss((now - lastOk) / 1000)} ago` : '…'} The analysis keeps running on the server.</p>}
      <p className="text-xs text-mute">You can close this tab: the result will be waiting in your archive.</p>
      {onCancel && <div className="flex items-center gap-3">
        <Button variant="quiet" className="min-h-[36px] px-2" loading={cancelling} onClick={async () => { setCancelling(true); await onCancel(); setCancelling(false) }}>Cancel analysis</Button>
        <span className="text-xs text-faint">{a.status === 'queued' ? 'It has not started, so it will not count toward today’s limit.' : 'It has started, so it still counts toward today’s limit.'}</span>
      </div>}
    </div>
  )
}

function Layers({ kind, vis, setVis }) {
  return (
    <fieldset>
      <legend className="label mb-2">Layers</legend>
      <div className="space-y-1">
        {LAYERS[kind].map(([k, l]) => (
          <label key={k} className="flex min-h-[36px] cursor-pointer items-center gap-3 text-sm">
            <input type="checkbox" className="h-4 w-4 accent-[#F2D16D]" checked={vis[k] !== false} onChange={(e) => setVis({ ...vis, [k]: e.target.checked })} />{l}
          </label>
        ))}
      </div>
    </fieldset>
  )
}

/** The flooded stretches that reconnect the most facilities. Choosing one flies the globe to it. */
function Reopen({ r, onFocus }) {
  if (reopenNote(r)) return <p className="text-xs text-mute">{reopenNote(r)}</p>
  if (!r.reopen?.length) return null
  return (
    <div>
      <p className="label mb-1">Roads to reopen first</p>
      <ol>{r.reopen.map((s) => (
        <li key={s.rank}><button type="button" onClick={() => onFocus(s)} className="flex min-h-[44px] w-full items-start gap-3 py-1.5 text-left text-sm hover:bg-white/5">
          <span aria-hidden="true" className="mt-0.5 grid size-5 shrink-0 place-items-center rounded-full font-mono text-xs text-ink" style={{ background: REOPEN_HEX }}>{s.rank}</span>
          <span className="min-w-0"><span className="block">Clear {reopenRoads(s)}</span><span className="block text-xs text-mute">Reconnects {reopenNames(s)}</span></span>
        </button></li>
      ))}</ol>
    </div>
  )
}

/** Cut-off and detour facilities, worst first. Choosing one flies the globe to it. */
function Affected({ facilities, onFocus }) {
  const [all, setAll] = useState(false)
  const rows = facilities.filter((f) => f.status !== 'accessible').sort((x, y) => (x.status === y.status ? x.name.localeCompare(y.name) : x.status === 'cut_off' ? -1 : 1))
  if (!rows.length) return null
  return (
    <div>
      <p className="label mb-1">Show on the globe</p>
      <ul>{(all ? rows : rows.slice(0, 5)).map((f) => (
        <li key={f.id}><button type="button" onClick={() => onFocus(f)} className="flex min-h-[36px] w-full items-center gap-2 text-left text-sm hover:bg-white/5">
          <span aria-hidden="true" className="size-2.5 shrink-0 rounded-full" style={{ background: STATUS_HEX[f.status] }} /><span className="min-w-0 truncate" title={f.name}>{f.name}</span><span className="ml-auto shrink-0 text-xs text-mute">{f.status === 'cut_off' ? 'cut off' : 'detour'}</span>
        </button></li>
      ))}</ul>
      {rows.length > 5 && <button type="button" className="min-h-[36px] text-sm text-gold hover:underline" onClick={() => setAll(!all)}>{all ? 'Show fewer' : `Show all ${rows.length}`}</button>}
    </div>
  )
}

function Summary({ a, geoState, onFocus }) {
  const r = a.result
  if (a.kind === 'detection') return (
    <div className="space-y-4">
      <div className="flex items-center gap-3"><LevelBadge level={r.severity} /><span className="text-xs text-mute">Confidence {r.confidence.level}</span></div>
      <div className="grid grid-cols-2 gap-4"><Stat label="Newly flooded" value={fmt(r.stats.flood_km2)} unit="km²" /><Stat label="Share of land seen" value={fmt(r.stats.flood_pct)} unit="%" /><Stat label="Land analysed" value={fmt(r.stats.land_km2 ?? r.stats.aoi_km2, 0)} unit="km²" /><Stat label="Radar drop" value={DROP[r.depth_proxy.category] || r.depth_proxy.category} /></div>
      <p className="text-xs text-mute">Land analysed is the part of the {fmt(r.stats.aoi_km2, 0)} km² place the radar saw in both periods, minus {fmt(r.stats.permanent_water_km2)} km² of permanent rivers and lakes{r.stats.no_radar_km2 > 0.5 ? `; ${fmt(r.stats.no_radar_km2, 0)} km² had no radar coverage` : ''}. Radar drop is how much darker flooded ground turned: a proxy for open, standing water, not a depth.</p>
      {geoState.error && <p role="alert" className="text-xs text-sev-severe">Flood polygons could not load: {geoState.error.message}</p>}
    </div>
  )
  if (a.kind === 'forecast') return (
    <div className="space-y-4">
      <div className="flex items-center gap-3"><LevelBadge level={r.peak.level} /><span className="text-sm">Highest flood signal {signal(r.peak.probability)} on {day(r.peak.date)}</span></div>
      <p className="text-xs text-mute">The signal measures how much the coming days look like the start of past floods. It is not the chance of a flood.</p>
      <Sparkline days={r.days} />
    </div>
  )
  if (a.kind === 'risk') return (
    <div className="space-y-3">
      <p className="label">Highest-risk {r.unit_label || 'district'}s</p>
      <ol className="space-y-2">{r.districts.slice(0, 5).map((d) => (
        <li key={d.id} className="flex items-center justify-between gap-2 text-sm"><span className="truncate">{d.name}</span><span className="flex shrink-0 items-center gap-2"><span className="font-mono text-xs text-mute" title={d.rain_points != null ? `${d.structural} from terrain, history and people + ${d.rain_points} from forecast rain` : undefined}>{Math.round(d.score)}</span><LevelBadge level={d.level} /></span></li>
      ))}</ol>
      <p className="text-xs text-mute">{r.rain_window ? <>Scores include forecast rain for {day(r.rain_window.start)} to {day(r.rain_window.end)} (up to 12 of 100 points); the rest is terrain, flood history and people. </> : null}“Low” means lowest in this area, not safe.</p>
      {geoState.error && <p role="alert" className="text-xs text-sev-severe">District map could not load: {geoState.error.message}</p>}
    </div>
  )
  const s = r.summary
  const scenario = r.flood_source === 'circle'
  return (
    <div className="space-y-4">
      {scenario && <div className="flex items-center gap-3"><LevelBadge level="scenario" /><span className="text-xs text-mute">What-if: roads in a drawn circle treated as flooded. No flood was observed.</span></div>}
      <div className="grid grid-cols-2 gap-4"><Stat label="Facilities" value={s.total} /><Stat label={scenario ? 'Would be cut off' : 'Cut off'} value={s.cut_off} /><Stat label={scenario ? 'Would need detour' : 'Need a detour'} value={s.limited} /><Stat label="Roads closed" value={fmt(s.roads_blocked_km)} unit="km" /></div>
      {s.by_type && Object.keys(s.by_type).length > 1 && (
        <ul className="space-y-1 text-xs text-mute">{Object.entries(s.by_type).map(([t, v]) => (
          <li key={t} className="flex justify-between gap-2"><span className="capitalize">{t.replace('_', ' ')}</span><span className="font-mono">{v.cut_off} cut off · {v.limited} detour · {v.total} total</span></li>
        ))}</ul>
      )}
      <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-mute">
        {[['#5fa777', 'accessible'], ['#e0be3c', 'limited'], ['#f05258', 'cut off']].map(([c, l]) => (
          <span key={l} className="inline-flex items-center gap-1.5"><span aria-hidden="true" className="size-2.5 rounded-full" style={{ background: c }} />{l}</span>
        ))}
        <span className="inline-flex items-center gap-1.5"><span aria-hidden="true" className="size-2.5 rounded-full border-2 border-[#F2D16D]" />route start</span>
      </p>
      <Reopen r={r} onFocus={onFocus} />
      <Affected facilities={r.facilities} onFocus={onFocus} />
      {geoState.error && <p role="alert" className="text-xs text-sev-severe">Route layers could not load: {geoState.error.message}</p>}
    </div>
  )
}

export default function ResultPanel({ job, geoState, vis, setVis, onNew, onLifeline, onFocus }) {
  const { analysis: a, error, loading, retry, cancel, reconnecting, lastOk } = job
  const head = useRef(null)
  const was = useRef(a?.status)
  useEffect(() => { if (a && ['queued', 'running'].includes(was.current) && a.status === 'succeeded') head.current?.focus(); was.current = a?.status }, [a?.status]) // eslint-disable-line react-hooks/exhaustive-deps
  if (loading && !a) return <div className="space-y-3"><Skeleton className="h-6 w-2/3" /><Skeleton className="h-24" /><Skeleton className="h-16" /></div>
  if (error && !a) return <AnalysisError error={error} onRetry={retry} title="Could not load this analysis" />
  if (!a) return null
  return (
    <div className="space-y-6">
      <div className="flex items-start justify-between gap-3">
        <div><p className="label">{KIND_LABEL[a.kind]}</p><h2 ref={head} tabIndex={-1} className="display mt-1 text-2xl leading-tight outline-none">{a.place.name}</h2>{periodLine(a) && <p className="mt-1 text-xs text-mute">{periodLine(a)}</p>}</div>
        <Button variant="quiet" className="-mr-2 -mt-2 min-h-[36px] shrink-0 px-2" onClick={onNew}>New analysis</Button>
      </div>
      {a.status !== 'succeeded' && <JobProgress a={a} onRetry={onNew} onCancel={a.status === 'queued' || a.status === 'running' ? cancel : null} reconnecting={reconnecting} lastOk={lastOk} />}
      {a.status === 'succeeded' && a.result && (
        <>
          <Summary a={a} geoState={geoState} onFocus={onFocus} />
          <Briefing b={a.result.briefing} />
          <Layers kind={a.kind} vis={vis} setVis={setVis} />
          <div className="flex flex-wrap gap-2">
            <LinkButton to={`/app/analyses/${a.id}`}>Open full report</LinkButton>
            {a.kind === 'detection' && (bboxKm2(a.place.bbox) <= LIMITS_KM2.lifeline
              ? <Button variant="ghost" onClick={() => onLifeline(a.id)}>Check lifeline access</Button>
              : <p className="text-xs text-faint">Lifeline access needs an area under {LIMITS_KM2.lifeline.toLocaleString()} km²; run a detection on a smaller place to check roads.</p>)}
          </div>
        </>
      )}
    </div>
  )
}
