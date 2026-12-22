import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { Bar, BarChart, CartesianGrid, Cell, ComposedChart, Line, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { analyses } from '../../api/endpoints'
import { useQuery } from '../../lib/useQuery'
import { AnalysisError, Button, LevelBadge, Skeleton, Stat } from '../../components/ui'
import Briefing from '../../components/Briefing'
import { KIND_LABEL, day, fmt, signal, when } from '../../lib/format'
import { LEVEL_HEX } from '../../lib/severity'
import { toast } from '../../app/toast'
import { JobProgress } from '../workspace/ResultPanel'

const AX = { stroke: '#76829400', tick: { fill: '#a0aab8', fontSize: 11 }, tickLine: false, axisLine: { stroke: '#ffffff22' } }
const TT = { contentStyle: { background: '#0d111a', border: '1px solid #ffffff22', fontSize: 12 }, labelStyle: { color: '#F0EADC' }, cursor: { fill: '#ffffff0d' } }
const Chart = ({ title, children, h = 260, desc }) => (
  <figure className="border border-hair p-4">
    <figcaption className="label mb-3">{title}</figcaption>
    <div style={{ height: h }} role="img" aria-label={desc || title}><ResponsiveContainer>{children}</ResponsiveContainer></div>
  </figure>
)
const Table = ({ head, rows, caption }) => (
  <div className="scroll-y max-h-[420px] border border-hair">
    <table className="w-full min-w-[520px] text-left text-sm">
      <caption className="sr-only">{caption}</caption>
      <thead className="sticky top-0 bg-ink-3"><tr>{head.map((h) => <th key={h} scope="col" className="label px-3 py-2 font-normal">{h}</th>)}</tr></thead>
      <tbody className="divide-y divide-white/[0.06]">{rows.map((r, i) => <tr key={i}>{r.map((c, j) => <td key={j} className="px-3 py-2">{c}</td>)}</tr>)}</tbody>
    </table>
  </div>
)

function Detection({ a }) {
  const r = a.result
  return (
    <>
      <div className="grid grid-cols-2 gap-5 sm:grid-cols-4"><Stat label="Newly flooded" value={fmt(r.stats.flood_km2)} unit="km²" /><Stat label="Share of land seen" value={fmt(r.stats.flood_pct)} unit="%" /><Stat label="Land analysed" value={fmt(r.stats.land_km2 ?? r.stats.aoi_km2, 0)} unit="km²" /><Stat label="Permanent water" value={fmt(r.stats.permanent_water_km2)} unit="km²" /><Stat label="Resolution" value={r.stats.resolution_m} unit="m" /><Stat label="Scenes before" value={r.stats.scenes_pre} /><Stat label="Scenes after" value={r.stats.scenes_post} /><Stat label="Threshold" value={fmt(r.stats.threshold_db, 2)} unit="dB" /><Stat label="Radar drop (not depth)" value={`${fmt(r.depth_proxy.mean_db_drop)} dB`} /></div>
      <div><p className="label mb-2">Before · after · change · flood</p><img src={analyses.fileUrl(a.id, r.panel_file)} alt="Four-panel comparison of radar before, after, change and detected flood" className="w-full border border-hair" /></div>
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
      <Chart title="Flood signal and rainfall by day" desc="Bars show rain in millimetres; the line shows how closely each day matches the onset of past reported floods (not the chance of a flood).">
        <ComposedChart data={data}><CartesianGrid stroke="#ffffff10" vertical={false} /><XAxis dataKey="label" {...AX} /><YAxis yAxisId="l" domain={[0, 100]} unit="%" {...AX} /><YAxis yAxisId="r" orientation="right" unit="mm" {...AX} /><Tooltip {...TT} />
          <Bar yAxisId="r" dataKey="precip_mm" name="Rain mm" fill="#4fb8ff55" /><Line yAxisId="l" dataKey="p" name="Flood signal (0–100)" stroke="#F2D16D" strokeWidth={2} dot={{ r: 3 }} /></ComposedChart>
      </Chart>
      <Table caption="Daily forecast" head={['Date', 'Flood signal', 'Level', 'Rain mm', '72h rain mm', 'Soil moisture', 'Discharge vs. median']} rows={r.days.map((d) => [day(d.date), signal(d.probability), <LevelBadge key={d.date} level={d.level} />, fmt(d.precip_mm), fmt(d.precip_72h_mm), fmt(d.soil_moisture, 2), d.discharge_ratio == null ? '–' : `${fmt(d.discharge_ratio, 2)}×`])} />
      <div><p className="label mb-2">What is driving this</p><Table caption="Forecast drivers" head={['Driver', 'Value', 'Percentile vs. local climate', 'Effect']} rows={r.drivers.map((d) => [d.label, `${fmt(d.value, 2)} ${d.unit}`, `${Math.round(d.percentile)}th`, d.direction === 'up' ? '▲ raises risk' : '▼ lowers risk'])} /></div>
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
      <Table caption="Facilities" head={['Facility', 'Type', 'Status', 'Normal route', 'Crisis route', 'Detour']} rows={r.facilities.map((f) => [f.name, f.type.replace('_', ' '), f.status === 'cut_off' ? '✕ Cut off' : f.status === 'limited' ? '! Limited' : '✓ Accessible', f.baseline_m == null ? '–' : `${fmt(f.baseline_m / 1000, 1)} km`, f.crisis_m == null ? 'No route' : `${fmt(f.crisis_m / 1000, 1)} km`, f.detour_factor == null ? '–' : `${fmt(f.detour_factor, 2)}×`])} />
    </>
  )
}
const BODY = { detection: Detection, forecast: Forecast, risk: Risk, lifeline: Lifeline }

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
    try { const { exportPdf } = await import('./pdf'); await exportPdf(a); toast('PDF saved', 'success') } catch { toast('Could not create the PDF. Try again.', 'error') } finally { setBusy('') }
  }
  const Body = a && BODY[a.kind]
  return (
    <div className="scroll-y h-full">
      <article className="mx-auto max-w-4xl space-y-8 px-5 py-10">
        <Link to="/app/archive" className="text-sm text-mute hover:text-ivory">← Archive</Link>
        {q.loading && !a && <div className="space-y-4"><Skeleton className="h-10 w-2/3" /><Skeleton className="h-40" /><Skeleton className="h-64" /></div>}
        {q.error && <AnalysisError error={q.error} onRetry={q.reload} title="Could not load this report" />}
        {a && (
          <>
            <header className="flex flex-wrap items-start justify-between gap-4">
              <div><p className="label">{KIND_LABEL[a.kind]} · {when(a.created_at)}</p><h1 className="display mt-1 text-4xl leading-tight">{a.title}</h1><p className="mt-1 text-sm text-mute">{a.place.name}</p></div>
              <div className="flex flex-wrap items-center gap-2">
                {a.level && <LevelBadge level={a.level} />}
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
              <>
                <Briefing b={a.result.briefing} />
                <Body a={a} />
              </>
            )}
          </>
        )}
      </article>
    </div>
  )
}
