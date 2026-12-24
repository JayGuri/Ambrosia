import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { Bar, BarChart, CartesianGrid, Cell, ComposedChart, Line, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { analyses } from '../../api/endpoints'
import { useQuery } from '../../lib/useQuery'
import { AnalysisError, Button, LevelBadge, Skeleton, Stat } from '../../components/ui'
import Briefing from '../../components/Briefing'
import { KIND_LABEL, day, fmt, ordinal, signal, when } from '../../lib/format'
import { LEVEL_HEX } from '../../lib/severity'
import { toast } from '../../app/toast'
import ReportMap from './ReportMap'
import { csvRows, geojsonFile, panelKey, periodLine, reopenNames, reopenNote, reopenRoads, runLines, sources, toCsv } from './runInfo'
import { JobProgress } from '../workspace/ResultPanel'

const AX = { stroke: '#76829400', tick: { fill: '#a0aab8', fontSize: 11 }, tickLine: false, axisLine: { stroke: '#ffffff22' } }
const TT = { contentStyle: { background: '#0d111a', border: '1px solid #ffffff22', fontSize: 12 }, labelStyle: { color: '#F0EADC' }, cursor: { fill: '#ffffff0d' } }
const Chart = ({ title, children, h = 260, desc }) => (
  <figure className="border border-hair p-4">
    <figcaption className="label mb-3">{title}</figcaption>
    <div style={{ height: h }} role="img" aria-label={desc || title}><ResponsiveContainer>{children}</ResponsiveContainer></div>
  </figure>
)
function Table({ head, rows, caption }) {
  const [all, setAll] = useState(false)
  const shown = all ? rows : rows.slice(0, 10)
  return (
  <div className="overflow-x-auto border border-hair">
    <table className="w-full min-w-[520px] text-left text-sm">
      <caption className="sr-only">{caption}</caption>
      <thead className="sticky top-0 bg-ink-3"><tr>{head.map((h) => <th key={h} scope="col" className="label px-3 py-2 font-normal">{h}</th>)}</tr></thead>
      <tbody className="divide-y divide-white/[0.06]">{shown.map((r, i) => <tr key={i}>{r.map((c, j) => <td key={j} className="px-3 py-2">{c}</td>)}</tr>)}</tbody>
    </table>
    {rows.length > 10 && <button type="button" className="w-full border-t border-hair px-3 py-2 text-sm text-gold hover:bg-white/5" onClick={() => setAll(!all)}>{all ? 'Show fewer' : `Show all ${rows.length}`}</button>}
  </div>
  )
}

function Detection({ a, fileUrl }) {
  const r = a.result
  return (
    <>
      <div className="grid grid-cols-2 gap-5 sm:grid-cols-4"><Stat label="Newly flooded" value={fmt(r.stats.flood_km2)} unit="km²" /><Stat label="Share of land seen" value={fmt(r.stats.flood_pct)} unit="%" /><Stat label="Land analysed" value={fmt(r.stats.land_km2 ?? r.stats.aoi_km2, 0)} unit="km²" /><Stat label="Permanent water" value={fmt(r.stats.permanent_water_km2)} unit="km²" /><Stat label="Resolution" value={r.stats.resolution_m} unit="m" /><Stat label="Scenes before" value={r.stats.scenes_pre} /><Stat label="Scenes after" value={r.stats.scenes_post} /><Stat label="Threshold" value={fmt(r.stats.threshold_db, 2)} unit="dB" /><Stat label="Radar drop (not depth)" value={`${fmt(r.depth_proxy.mean_db_drop)} dB`} /></div>
      <figure><p className="label mb-2">Before · after · change · flood</p><img src={fileUrl(r.panel_file)} alt="Four-panel comparison of radar before, after, change and detected flood" className="w-full border border-hair" />
        <figcaption className="mt-2 space-y-0.5 text-xs text-mute">{panelKey(a.place?.bbox || r.overlay.bbox).map((x) => <p key={x}>{x}</p>)}</figcaption></figure>
      <div className="border border-hair p-4"><p className="label">Confidence: {r.confidence.level}</p><ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-mute">{r.confidence.reasons.map((x) => <li key={x}>{x}</li>)}</ul>
        {r.comparison && <p className="mt-3 text-sm">Compared with your earlier detection: {fmt(r.comparison.previous_flood_km2)} km² then, {r.comparison.change_pct > 0 ? '+' : ''}{fmt(r.comparison.change_pct)}% now.</p>}</div>
      {r.patches.length > 0 && <>
        <Chart title="Largest flooded patches (km²)" desc="Bar chart of the largest flooded patch areas">
          <BarChart data={r.patches.slice(0, 12)}><CartesianGrid stroke="#ffffff10" vertical={false} /><XAxis dataKey="id" {...AX} /><YAxis {...AX} /><Tooltip {...TT} /><Bar dataKey="area_km2" name="Area km²">{r.patches.slice(0, 12).map((p) => <Cell key={p.id} fill={LEVEL_HEX[p.level]} />)}</Bar></BarChart>
        </Chart>
        <Table caption="Flooded patches" head={['Patch', 'Area km²', 'Lat', 'Lon', 'Level']} rows={r.patches.map((p) => [p.id, fmt(p.area_km2, 2), p.lat.toFixed(4), p.lon.toFixed(4), <LevelBadge key={p.id} level={p.level} />])} />
      </>}
    </>
  )
}
function Forecast({ a }) {
  const r = a.result
  const data = r.days.map((d) => ({ ...d, label: day(d.date), p: Math.round(d.probability * 100) }))
  return (
    <>
      <div className="grid grid-cols-2 gap-5 sm:grid-cols-4"><Stat label="Highest flood signal" value={signal(r.peak.probability)} /><Stat label="On" value={day(r.peak.date)} /><Stat label="Model ROC-AUC" value={fmt(r.model.roc_auc, 2)} /><Stat label="River gauge" value={r.river.has_river ? 'Nearby' : 'None'} /></div>
      <Chart title="Flood signal (0 to 100, line) and rain (mm, bars)" desc="Bars show rain in millimetres; the line shows how closely each day matches the onset of past reported floods (not the chance of a flood).">
        <ComposedChart data={data}><CartesianGrid stroke="#ffffff10" vertical={false} /><XAxis dataKey="label" {...AX} /><YAxis yAxisId="l" domain={[0, 100]} {...AX} /><YAxis yAxisId="r" orientation="right" unit="mm" {...AX} /><Tooltip {...TT} />
          <Bar yAxisId="r" dataKey="precip_mm" name="Rain mm" fill="#4fb8ff55" /><Line yAxisId="l" dataKey="p" name="Flood signal (0–100)" stroke="#F2D16D" strokeWidth={2} dot={({ cx, cy, payload }) => <circle key={payload.date} cx={cx} cy={cy} r={5} fill={LEVEL_HEX[payload.level]} stroke="#07090e" strokeWidth={2} />} /></ComposedChart>
      </Chart>
      <Table caption="Daily forecast" head={['Date', 'Flood signal', 'Level', 'Rain mm', '72h rain mm', 'Soil moisture', 'Discharge vs. median']} rows={r.days.map((d) => [day(d.date), signal(d.probability), <LevelBadge key={d.date} level={d.level} />, fmt(d.precip_mm), fmt(d.precip_72h_mm), fmt(d.soil_moisture, 2), d.discharge_ratio == null ? '–' : `${fmt(d.discharge_ratio, 2)}×`])} />
      <div><p className="label mb-2">What is driving this</p><Table caption="Forecast drivers" head={['Driver', 'Value', 'Percentile vs. local climate', 'Effect']} rows={r.drivers.map((d) => [d.label, `${fmt(d.value, 2)} ${d.unit}`, ordinal(d.percentile), d.direction === 'up' ? '▲ raises risk' : '▼ lowers risk'])} /></div>
    </>
  )
}
function Risk({ a }) {
  const r = a.result
  return (
    <>
      <p className="text-sm text-mute">Score = {Math.round(r.weights.hazard * 100)}% hazard + {Math.round(r.weights.exposure * 100)}% exposure + {Math.round(r.weights.vulnerability * 100)}% vulnerability, over {r.districts.length} {r.unit_label || 'units'}.{r.rain_window ? ` Hazard includes forecast rain for ${day(r.rain_window.start)} to ${day(r.rain_window.end)}, worth up to 12 points.` : ''} “Low” means lowest in this area, not safe.</p>
      <Chart title={`Risk score by ${r.unit_label || "district"}`} h={Math.max(240, Math.min(r.districts.length, 20) * 28)} desc="Ranked horizontal bars of district risk score">
        <BarChart data={r.districts.slice(0, 20)} layout="vertical" margin={{ left: 20 }}><CartesianGrid stroke="#ffffff10" horizontal={false} /><XAxis type="number" domain={[0, 100]} {...AX} /><YAxis type="category" dataKey="name" width={110} {...AX} /><Tooltip {...TT} />
          <Bar dataKey="score" name="Score">{r.districts.slice(0, 20).map((d) => <Cell key={d.id} fill={LEVEL_HEX[d.level]} />)}</Bar></BarChart>
      </Chart>
      <Table caption="District risk"
        head={[cap(r.unit_label || 'district'), 'Score', 'From rain', 'Level', 'Population', 'Low-lying', 'Built-up', ...(r.flood_source ? ['Flooded now'] : []), 'Drivers']}
        rows={r.districts.map((d) => [d.name, fmt(d.score, 0), d.rain_points == null ? '–' : `+${d.rain_points}`, <LevelBadge key={d.id} level={d.level} />, fmt(d.population, 0), `${fmt(d.low_lying_pct, 0)}%`, `${fmt(d.built_pct, 0)}%`, ...(r.flood_source ? [`${fmt(d.flooded_pct, 0)}%`] : []), d.drivers.join('; ')])} />
    </>
  )
}
function Lifeline({ a }) {
  const r = a.result, s = r.summary
  const data = [['Accessible', s.accessible, '#5fa777'], ['Limited', s.limited, '#e0be3c'], ['Cut off', s.cut_off, '#f05258']].map(([name, n, fill]) => ({ name, n, fill }))
  return (
    <>
      <div className="grid grid-cols-2 gap-5 sm:grid-cols-4"><Stat label="Facilities" value={s.total} /><Stat label="Cut off" value={s.cut_off} /><Stat label="Limited" value={s.limited} /><Stat label="Roads blocked" value={fmt(s.roads_blocked_km)} unit="km" /></div>
      <Chart title="Facility access" h={200} desc="Counts of accessible, limited and cut-off facilities"><BarChart data={data}><CartesianGrid stroke="#ffffff10" vertical={false} /><XAxis dataKey="name" {...AX} /><YAxis allowDecimals={false} {...AX} /><Tooltip {...TT} /><Bar dataKey="n" name="Facilities">{data.map((d) => <Cell key={d.name} fill={d.fill} />)}</Bar></BarChart></Chart>
      {r.reopen?.length > 0 && <div><p className="label mb-2">Roads to reopen first</p>
        <Table caption="Roads to reopen first" head={['Order', 'Flooded road to clear', 'Reconnects', 'Facilities']} rows={r.reopen.map((x) => [x.rank, reopenRoads(x), x.reconnects.length, reopenNames(x, 8)])} />
        <p className="mt-2 text-xs text-mute">Ranked by facilities reconnected per kilometre cleared; each step assumes the ones above it are done. Flood depth and road damage are not known, so check on the ground first.</p></div>}
      {reopenNote(r) && <p className="text-sm text-mute">{reopenNote(r)}</p>}
      <Table caption="Facilities" head={['Facility', 'Type', 'Status', 'Normal route', 'Crisis route', 'Detour']} rows={r.facilities.map((f) => [f.name, f.type.replace('_', ' '), f.status === 'cut_off' ? '✕ Cut off' : f.status === 'limited' ? '! Limited' : '✓ Accessible', f.baseline_m == null ? '–' : `${fmt(f.baseline_m / 1000, 1)} km`, f.crisis_m == null ? 'No route' : `${fmt(f.crisis_m / 1000, 1)} km`, f.detour_factor == null ? '–' : `${fmt(f.detour_factor, 2)}×`])} />
    </>
  )
}
const BODY = { detection: Detection, forecast: Forecast, risk: Risk, lifeline: Lifeline }

function download(name, text, type) {
  const url = URL.createObjectURL(new Blob([text], { type }))
  const el = Object.assign(document.createElement('a'), { href: url, download: name })
  document.body.append(el); el.click(); el.remove(); setTimeout(() => URL.revokeObjectURL(url), 1000)
}

/** The result, how it was run, its data sources and downloads. Shared by the owner's report and public links. */
export function ReportBody({ a, fileUrl }) {
  const Body = BODY[a.kind]
  const gj = geojsonFile(a)
  const base = `ambrosia-${a.kind}-${a.id.slice(0, 8)}`
  return (
    <>
      <Briefing b={a.result.briefing} />
      {gj && <ReportMap a={a} url={fileUrl(gj)} />}
      <Body a={a} fileUrl={fileUrl} />
      <section aria-labelledby="how" className="border border-hair p-4">
        <h2 id="how" className="label">How this was run</h2>
        <dl className="mt-3 grid gap-x-6 gap-y-2 text-sm sm:grid-cols-[max-content_1fr]">
          {runLines(a).map(([k, v]) => <div key={k} className="contents"><dt className="text-mute">{k}</dt><dd>{v}</dd></div>)}
        </dl>
        <h3 className="label mt-5">Data sources</h3>
        <ul className="mt-2 space-y-1 text-xs text-mute">{sources(a).map((s) => <li key={s}>{s}</li>)}</ul>
        <p className="mt-3 text-xs text-faint">Decision support, not an official warning. <Link to="/methodology" className="underline hover:text-ivory">How the analyses work</Link>.</p>
      </section>
      <section aria-labelledby="dl" className="flex flex-wrap items-center gap-2">
        <h2 id="dl" className="label mr-2">Download</h2>
        {gj && <Button as="a" variant="ghost" href={fileUrl(gj)} download={`${base}.geojson`}>Map data (GeoJSON)</Button>}
        <Button variant="ghost" onClick={() => download(`${base}.csv`, toCsv(csvRows(a)), 'text/csv;charset=utf-8')}>Table (CSV)</Button>
      </section>
    </>
  )
}

function Share({ a, onChange }) {
  const [busy, setBusy] = useState(false)
  const url = a.share_token ? `${window.location.origin}/s/${a.share_token}` : null
  const run = async (fn, msg) => { setBusy(true); try { await fn(); onChange(); toast(msg, 'success') } catch (e) { toast(e.message, 'error') } finally { setBusy(false) } }
  if (!url) return <Button variant="ghost" loading={busy} onClick={() => run(() => analyses.share(a.id), 'Share link created')}>Share link</Button>
  return (
    <div className="flex w-full flex-wrap items-center gap-2 border border-hair p-3 text-sm">
      <span className="label">Anyone with this link can view this report</span>
      <input readOnly value={url} aria-label="Share link" onFocus={(e) => e.target.select()} className="min-h-[36px] min-w-0 flex-1 rounded-sm border border-hair bg-ink-3 px-2 font-mono text-xs" />
      <Button variant="ghost" className="min-h-[36px]" onClick={() => navigator.clipboard.writeText(url).then(() => toast('Link copied', 'success'), () => toast('Copy failed: select the link and copy it.', 'error'))}>Copy</Button>
      <Button variant="quiet" className="min-h-[36px]" loading={busy} onClick={() => run(() => analyses.unshare(a.id), 'Link turned off')}>Turn off link</Button>
    </div>
  )
}

const cap = (x) => x.charAt(0).toUpperCase() + x.slice(1)

export default function Report() {
  const { id } = useParams()
  const nav = useNavigate()
  const q = useQuery(() => analyses.get(id), [id])
  const [confirm, setConfirm] = useState(false)
  const [busy, setBusy] = useState('')
  const a = q.data?.analysis
  useEffect(() => { document.title = `${a?.title || 'Report'} · Ambrosia` }, [a])
  useEffect(() => { // keep polling if the analysis is still running
    if (!a || !['queued', 'running'].includes(a.status)) return
    const t = setTimeout(q.reload, 2000); return () => clearTimeout(t)
  }, [a]) // eslint-disable-line react-hooks/exhaustive-deps

  async function del() {
    setBusy('delete')
    try { await analyses.remove(id); toast('Analysis deleted', 'success'); nav('/app/archive') } catch (e) { toast(e.message, 'error'); setBusy('') }
  }
  async function pdf() {
    setBusy('pdf')
    try { const { exportPdf } = await import('./pdf'); await exportPdf(a, (n) => analyses.fileUrl(a.id, n)); toast('PDF saved', 'success') } catch { toast('Could not create the PDF. Try again.', 'error') } finally { setBusy('') }
  }
  return (
    <div className="scroll-y h-full">
      <article className="mx-auto max-w-4xl space-y-8 px-5 py-10">
        <Link to="/app/archive" className="text-sm text-mute hover:text-ivory">← Archive</Link>
        {q.loading && !a && <div className="space-y-4"><Skeleton className="h-10 w-2/3" /><Skeleton className="h-40" /><Skeleton className="h-64" /></div>}
        {q.error && <AnalysisError error={q.error} onRetry={q.reload} title="Could not load this report" />}
        {a && (
          <>
            <header className="flex flex-wrap items-start justify-between gap-4">
              <div><p className="label">{KIND_LABEL[a.kind]} · {when(a.created_at)}</p><h1 className="display mt-1 text-4xl leading-tight">{a.place.name}</h1>{periodLine(a) && <p className="mt-1 text-sm text-mute">{periodLine(a)}</p>}{a.level && <div className="mt-3 flex"><LevelBadge level={a.level} /></div>}</div>
              <div className="flex flex-wrap items-center gap-2">
                {a.status === 'succeeded' && <Share a={a} onChange={q.reload} />}
                {a.status === 'succeeded' && <Button variant="ghost" loading={busy === 'pdf'} onClick={pdf}>Export PDF</Button>}
                <Button as={Link} to={`/app?a=${a.id}`} variant="ghost">View on globe</Button>
                <Button variant="danger" onClick={() => setConfirm(true)}>Delete</Button>
              </div>
            </header>
            {confirm && (
              <div role="alertdialog" aria-labelledby="dlg" className="border border-sev-severe/40 bg-sev-severe/5 p-4">
                <p id="dlg" className="font-medium">Delete this analysis and its files? This cannot be undone.</p>
                <div className="mt-3 flex gap-2"><Button variant="danger" loading={busy === 'delete'} onClick={del}>Delete permanently</Button><Button variant="ghost" onClick={() => setConfirm(false)} autoFocus>Cancel</Button></div>
              </div>
            )}
            {a.status !== 'succeeded' ? <JobProgress a={a} onRetry={() => nav('/app')} /> : (
              <ReportBody a={a} fileUrl={(n) => analyses.fileUrl(a.id, n)} />
            )}
          </>
        )}
      </article>
    </div>
  )
}
