import { KIND_LABEL, when, fmt, signal, day } from '../../lib/format'
import { panelKey, periodLine, reopenNames, reopenNote, reopenRoads, runLines, sources } from './runInfo'

async function imageData(url) {
  try {
    const blob = await (await fetch(url, { credentials: 'include' })).blob()
    return await new Promise((res) => { const r = new FileReader(); r.onload = () => res(r.result); r.readAsDataURL(blob) })
  } catch { return null }
}

export function summaryLines(a) {
  const r = a.result
  if (a.kind === 'detection') return [`Severity: ${r.severity} (confidence ${r.confidence.level})`, `Newly flooded: ${fmt(r.stats.flood_km2)} km2, ${fmt(r.stats.flood_pct)}% of the ${fmt(r.stats.land_km2 ?? r.stats.aoi_km2, 0)} km2 of land the radar saw (place: ${fmt(r.stats.aoi_km2, 0)} km2)`, `Permanent water excluded: ${fmt(r.stats.permanent_water_km2)} km2`, `Scenes: ${r.stats.scenes_pre} before, ${r.stats.scenes_post} after; threshold ${fmt(r.stats.threshold_db, 2)} dB (${r.stats.threshold_method})`]
  if (a.kind === 'forecast') return [`Highest flood signal: ${signal(r.peak.probability)} on ${day(r.peak.date)} (${r.peak.level}). The signal is not a chance of flooding.`, ...r.days.map((d) => `${day(d.date)}: signal ${signal(d.probability)}, rain ${fmt(d.precip_mm)} mm`)]
  if (a.kind === 'risk') return r.districts.slice(0, 15).map((d, i) => `${i + 1}. ${d.name}: score ${fmt(d.score, 0)}${d.rain_points ? ` (${d.rain_points} from forecast rain)` : ''}, ${d.level}, pop ${fmt(d.population, 0)}`)
  return [...(r.flood_source === 'circle' ? ['Scenario: roads inside a drawn circle are treated as flooded. No flood was observed.'] : []), `Facilities: ${r.summary.total}; accessible ${r.summary.accessible}, limited ${r.summary.limited}, cut off ${r.summary.cut_off}`, `Blocked roads: ${fmt(r.summary.roads_blocked_km)} km`, ...(r.reopen || []).map((x) => `Reopen ${x.rank}: ${reopenRoads(x)}. Reconnects ${reopenNames(x, 8)}`), ...[reopenNote(r)].filter(Boolean), ...r.facilities.filter((f) => f.status !== 'accessible').slice(0, 20).map((f) => `${f.name} (${f.type}): ${f.status}`)]
}

/** jsPDF is imported on demand so it never touches the main bundle. */
export async function exportPdf(a, fileUrl) {
  const { jsPDF } = await import('jspdf')
  const doc = new jsPDF({ unit: 'pt', format: 'a4' })
  const W = doc.internal.pageSize.getWidth(), M = 48
  let y = M
  const para = (text, size = 10, gap = 6, bold = false) => {
    doc.setFont('helvetica', bold ? 'bold' : 'normal'); doc.setFontSize(size)
    for (const line of doc.splitTextToSize(String(text), W - 2 * M)) {
      if (y > 780) { doc.addPage(); y = M }
      doc.text(line, M, y); y += size * 1.35
    }
    y += gap
  }
  para('AMBROSIA  |  Flood intelligence report', 9, 10)
  para(a.title, 20, 4, true)
  para(`${KIND_LABEL[a.kind]} · ${a.place.name} · ${when(a.created_at)}`, 10, periodLine(a) ? 2 : 14)
  if (periodLine(a)) para(periodLine(a), 10, 14)
  const b = a.result.briefing
  para(b.headline, 13, 6, true)
  b.bullets.forEach((x) => para(`- ${x}`, 10, 2))
  y += 8; para('Key figures', 12, 4, true)
  summaryLines(a).forEach((x) => para(x, 10, 1))
  if (a.kind === 'detection') {
    const img = await imageData(fileUrl(a.result.panel_file))
    if (img) { y += 10; const h = (W - 2 * M) * 0.5; if (y + h > 800) { doc.addPage(); y = M } doc.addImage(img, 'PNG', M, y, W - 2 * M, h, undefined, 'FAST'); y += h + 10 }
    panelKey(a.place?.bbox || a.result.overlay.bbox).forEach((x) => para(x, 8, 1))
    const patches = a.result.patches || []
    if (patches.length) { y += 8; para('Largest flooded patches', 12, 4, true); patches.slice(0, 15).forEach((p) => para(`${p.id}. ${fmt(p.area_km2, 2)} km² at ${p.lat.toFixed(4)}, ${p.lon.toFixed(4)} (${p.level})`, 9, 1)) }
  }
  if (b.caveats?.length) { y += 8; para('Caveats', 12, 4, true); b.caveats.forEach((x) => para(`- ${x}`, 9, 2)) }
  y += 8; para('How this was run', 12, 4, true); runLines(a).forEach(([k, v]) => para(`${k}: ${v}`, 9, 1))
  y += 8; para('Data sources', 12, 4, true); sources(a).forEach((x) => para(x, 8, 1))
  y += 6; para('Decision support only; not an official warning.', 8, 0)
  doc.save(`ambrosia-${a.kind}-${a.id.slice(0, 8)}.pdf`)
}
