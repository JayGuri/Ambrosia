import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { forecast } from '../../api/endpoints'
import { useQuery } from '../../lib/useQuery'
import { ErrorState, Logo, Skeleton, Stat } from '../../components/ui'
import { fmt, when } from '../../lib/format'

const Sec = ({ id, title, children }) => (
  <section id={id} className="scroll-mt-6 border-t border-hair py-12">
    <h2 className="display text-3xl sm:text-4xl">{title}</h2>
    <div className="mt-5 max-w-2xl space-y-4 text-ivory/85">{children}</div>
  </section>
)

const CONTENTS = [['data', 'Data sources'], ['reading', 'How to read these numbers'], ['detection', 'Flood detection'], ['forecast', 'Flood forecast'], ['risk', 'District risk'], ['lifeline', 'Lifeline access'], ['limitations', 'Limitations']]

/** Beside the text on wide screens, following the reader; a wrapped row of links above it on phones. */
function Contents() {
  const [here, setHere] = useState('data')
  useEffect(() => {
    if (!('IntersectionObserver' in window)) return
    const io = new IntersectionObserver((es) => es.forEach((e) => e.isIntersecting && setHere(e.target.id)), { rootMargin: '-15% 0px -75% 0px' })
    CONTENTS.forEach(([id]) => { const el = document.getElementById(id); if (el) io.observe(el) })
    return () => io.disconnect()
  }, [])
  return (
    <nav aria-label="On this page" className="mb-10 mt-8 lg:sticky lg:top-12 lg:order-2 lg:mb-0 lg:mt-12 lg:self-start">
      <ul className="flex flex-wrap gap-x-5 lg:block">
        {CONTENTS.map(([id, t]) => <li key={id}><a href={`#${id}`} aria-current={here === id ? 'location' : undefined} className={`block py-2 text-sm hover:text-ivory ${here === id ? 'text-mute lg:text-gold' : 'text-mute'}`}>{t}</a></li>)}
      </ul>
    </nav>
  )
}

export default function Methodology() {
  const m = useQuery(() => forecast.model(), [])
  useEffect(() => {
    document.title = 'Methodology · Ambrosia'
    // This page is lazy-loaded, so the browser's own jump to #section happens before the section exists.
    const id = decodeURIComponent(window.location.hash.slice(1))
    if (id) document.getElementById(id)?.scrollIntoView()
  }, [])
  const d = m.data
  return (
    <div>
      <header className="flex items-center justify-between px-6 py-5 sm:px-12"><Logo /><Link to="/app" className="text-sm text-gold hover:underline">Open workspace</Link></header>
      <main id="main" className="mx-auto max-w-5xl px-6 pb-24">
        <h1 className="display pt-10 text-5xl sm:text-6xl">Methodology</h1>
        <p className="mt-5 max-w-2xl text-lg text-mute">What each analysis computes, which data it uses, how well the forecast model performs, and where it can be wrong.</p>
        <div className="lg:mt-12 lg:grid lg:grid-cols-[minmax(0,1fr)_210px] lg:gap-16">
        <Contents />
        <div className="min-w-0">

        <Sec id="data" title="Data sources">
          <ul className="list-disc space-y-2 pl-5 marker:text-gold">
            <li><strong>Sentinel-1 radar</strong> (Copernicus / ESA) via Microsoft Planetary Computer: flood detection.</li>
            <li><strong>GloFAS</strong> river discharge and <strong>ERA5</strong> reanalysis, served by Open-Meteo: forecast features and local climate.</li>
            <li><strong>Copernicus DEM, ESA WorldCover, JRC Global Surface Water and Meta population grids</strong>: terrain, built-up area, permanent water and people exposed.</li>
            <li><strong>OpenStreetMap</strong> (© contributors): places, administrative boundaries, roads and facilities.</li>
            <li><strong>GDACS</strong>: recorded flood events used as training labels.</li>
          </ul>
        </Sec>
        <Sec id="reading" title="How to read these numbers">
          <p>Every result carries one of five levels: none, low, moderate, high or severe. The level is set differently for each analysis, so read it with the number next to it.</p>
          <div className="mt-4 overflow-x-auto">
            {/* Phones: each row becomes a small block, so nothing is hidden behind a sideways scroll. */}
            <table className="w-full text-left text-sm max-sm:[&_td]:block max-sm:[&_td]:py-1 max-sm:[&_thead]:hidden max-sm:[&_tr]:block max-sm:[&_tr]:py-3">
              <thead className="text-mute"><tr><th className="py-2 pr-4 font-normal">Analysis</th><th className="pr-4 font-normal">The number</th><th className="font-normal">Levels</th></tr></thead>
              <tbody className="align-top">
                <tr className="border-t border-hair"><td className="py-2 pr-4 text-ivory">Flood detection</td><td className="pr-4">Share of the observed land that is newly under water</td><td>none below 0.5 km² or 0.2%; low under 2%; moderate under 8%; high under 20%; severe from 20%</td></tr>
                <tr className="border-t border-hair"><td className="py-2 pr-4 text-ivory">Flood forecast</td><td className="pr-4">Flood signal out of 100 for each day</td><td>none under 20; low under 40; moderate under 60; high under 80; severe from 80</td></tr>
                <tr className="border-t border-hair"><td className="py-2 pr-4 text-ivory">District risk</td><td className="pr-4">Score out of 100, of which a part comes from forecast rain</td><td>none under 15; low under 35; moderate under 55; high under 75; severe from 75</td></tr>
                <tr className="border-t border-hair"><td className="py-2 pr-4 text-ivory">Lifeline access</td><td className="pr-4">Facilities cut off or on a detour of 20% or more</td><td>none if every facility is reached as usual; severe if 30% or more are cut off; high from 10%; moderate if any is cut off or a fifth or more are on detours; low otherwise. A what-if circle is labelled Scenario instead.</td></tr>
              </tbody>
            </table>
          </div>
          <ul className="mt-4 list-disc space-y-1.5 pl-5">
            <li>A flood signal of 60/100 is not a 60% chance of flooding. When the model was tested, about 60 in 100 days that scored 60 were the first day of a recorded flood, but the test sample held far more flood days than real life does, so the true daily chance is much lower. Use it to compare days and places.</li>
            <li>The radar drop shown with a detection says how strongly flooded ground darkened (weak under 4 dB, moderate under 7 dB, strong above). It is not water depth.</li>
            <li>Confidence tells you how much of the area the radar saw and how cleanly water separated from dry land. Low confidence is a reason to check the map before acting on the number.</li>
          </ul>
        </Sec>
        <Sec id="detection" title="Flood detection">
          <p>We build median radar composites for a reference period (normal conditions) and the period to check, then take the difference in backscatter (dB). Open water reflects radar away from the sensor, so newly flooded land turns darker. When the change separates cleanly into two groups, the threshold is chosen automatically (Otsu, kept between −3 and −1.5 dB); otherwise a fixed −3 dB is used, and a pixel counts as flooded only if it is also below an absolute water level.</p>
          <p className="mt-3"><strong>How accurate it is.</strong> We compared it with Sen1Floods11, a public set of map tiles whose water was drawn by hand, mainly from optical satellite images. On 91 tiles from 10 floods that we did not use to set it up, 81% of the pixels we marked as newly flooded were water, and we found 39% of the newly flooded pixels. It works best on wide open water (66% overlap in Nigeria, 65% in Cambodia) and worst on shallow or overgrown floods (1% in Sri Lanka, 11% in Ghana). So read the area as a minimum. On bare farmland with no flood it can still mark up to about 2% of the land.</p>
          <p className="mt-3">Permanent water, steep slopes and tiny speckle patches are removed. Areas are measured geodesically. Confidence combines scene coverage with how cleanly the change separates from noise.</p>
        </Sec>
        <Sec id="forecast" title="Flood forecast">
          <p>A gradient-boosted classifier scores each of the next seven days from forecast rainfall totals, soil moisture, river discharge and location. It is trained on the onset days of GDACS flood events against matched non-flood days at the same places, and validated by holding out whole events. Its percentages are calibrated against that matched sample: they say how flood-like the conditions are, and they are not the real-world daily chance of a flood, which is far lower.</p>
          {m.loading ? <Skeleton className="h-28" /> : m.error ? <ErrorState error={m.error} onRetry={m.reload} title="Model card unavailable" /> : (
            <div className="space-y-4 border border-hair p-5">
              <p className="label">Model {d.version} · trained {when(d.trained_at)} · {fmt(d.events, 0)} events · {fmt(d.samples, 0)} samples</p>
              <div className="grid grid-cols-2 gap-5 sm:grid-cols-4">
                <Stat label="ROC-AUC (3-day rain alone)" value={`${fmt(d.metrics.roc_auc, 3)} (${fmt(d.baselines?.rain_3day?.roc_auc, 3)})`} />
                <Stat label="PR-AUC (3-day rain alone)" value={`${fmt(d.metrics.pr_auc, 3)} (${fmt(d.baselines?.rain_3day?.pr_auc, 3)})`} />
                <Stat label="Brier (base rate)" value={`${fmt(d.metrics.brier_calibrated, 3)} (${fmt(d.metrics.brier_base_rate, 3)})`} />
              </div>
              <p className="text-sm text-mute">{d.evaluation} PR-AUC by chance would be {fmt(d.positive_rate, 3)}; lower Brier is better.</p>
              {d.calibration?.length > 0 && (
                <table className="w-full text-left text-sm">
                  <caption className="label pb-2 text-left">Calibration on held-out events</caption>
                  <thead className="text-mute"><tr><th className="py-1 font-normal">Predicted</th><th className="font-normal">Rows</th><th className="font-normal">Mean predicted</th><th className="font-normal">Observed</th></tr></thead>
                  <tbody className="font-mono">{d.calibration.map((r) => (
                    <tr key={r.bin} className="border-t border-hair"><td className="py-1">{r.bin}</td><td>{fmt(r.n, 0)}</td><td>{fmt(r.mean_predicted, 2)}</td><td>{fmt(r.observed_rate, 2)}</td></tr>
                  ))}</tbody>
                </table>
              )}
              {/* Sparse, miscalibrated bins are flagged from the card itself, so the note stays true after retraining. */}
              {d.calibration?.filter((r) => r.n < 100 && Math.abs(r.mean_predicted - r.observed_rate) > 0.1).map((r) => (
                <p key={r.bin} className="text-sm text-sev-moderate">The {r.bin} band rests on only {r.n} test rows and is over{r.mean_predicted > r.observed_rate ? '' : '/under'}-confident: it predicted {fmt(r.mean_predicted, 2)} where {fmt(r.observed_rate, 2)} happened. Read a signal of 80 or more as "high", not as near-certain.</p>
              ))}
              <p className="text-sm text-mute">Features: {d.features.map((f) => f.label).join('; ')}.</p>
              {d.limitations?.length > 0 && <ul className="list-disc space-y-1 pl-5 text-sm text-mute">{d.limitations.map((l) => <li key={l}>{l}</li>)}</ul>}
            </div>
          )}
        </Sec>
        <Sec id="risk" title="District risk">
          <p>Score = 100 × (0.5 × hazard + 0.3 × exposure + 0.2 × vulnerability), each part between 0 and 1 on fixed scales, so a score means the same thing in every country.</p>
          <ul className="mt-3 list-disc space-y-1.5 pl-5">
            <li><strong>Hazard</strong>: share of land that is low-lying (within 10 m of the lowest ground within 2 km; full weight at 60%), share of land that has flooded seasonally since 1984 (JRC; full at 10%), and rain forecast for the next 72 hours (full at 150 mm), weighted 45 / 30 / 25.</li>
            <li><strong>Exposure</strong>: population density on a log scale (full at 10,000 per km²) and built-up share (full at 30%), weighted 60 / 40. Built-up share alone where population data is missing.</li>
            <li><strong>Vulnerability</strong>: share of residents living on low-lying land (full at 60%) and how few hospitals OpenStreetMap maps per 100,000 people, weighted 60 / 40.</li>
          </ul>
          <p className="mt-3">If you have run a flood detection over the same area, each unit also shows how much of it is flooded now. That is reported beside the score, not mixed into it.</p>
        </Sec>
        <Sec id="lifeline" title="Lifeline access">
          <p>We download the drivable road network, remove roads that intersect the flood, and compare shortest paths from a hub to each facility before and during the flood. A facility is <em>limited</em> if the detour is 20% or more longer and <em>cut off</em> if no route remains or it stands in the water. The hub is the place centre unless you choose one; if the centre is flooded, routes start from the nearest dry road and the report says how far away that is.</p>
          <p className="mt-3"><strong>Roads to reopen first.</strong> For every facility that is cut off but stands on dry ground, we find the way in that crosses the least flooded road. We then rank those flooded stretches by how many facilities each one reconnects per kilometre cleared, treating anything under 250 m as 250 m so that a puddle does not outrank a main road. Each step assumes the ones above it are done. The ranking knows where the water is, not how deep it is or whether a road is damaged, so check on the ground before sending anyone.</p>
        </Sec>
        <Sec id="limitations" title="Limitations">
          <ul className="list-disc space-y-2 pl-5 marker:text-gold">
            <li>Radar can miss floods under dense vegetation or in built-up areas, and can over-report on smooth sand or wet snow.</li>
            <li>Pixel size depends on the server. With under 1.5 GB of memory (free hosting), detection uses coarser pixels: for Larkana in 2022, about 80 m instead of 45 m, which found 1,372 km² instead of 1,487 km². Each result states its resolution; compare runs with the same one.</li>
            <li>A detection depends on the periods you choose. For Larkana in 2022, a check period of 25 August to 10 September against June found 1,487 km²; 25 August to 20 September against 1 June to 10 July found 873 km², because the water was receding and early-July rain had already wetted the reference. Compare runs that use the same periods.</li>
            <li>“Radar drop” (how much darker flooded ground turned) is a proxy for open, standing water, not a depth in metres.</li>
            <li>The forecast is trained on reported events, which are biased toward populated and well-covered regions.</li>
            <li>The risk score is a transparent index, not a validated loss model.</li>
            <li>OpenStreetMap coverage varies, so road and facility results are weaker where mapping is sparse.</li>
            <li>Ambrosia supports decisions. It is not an official warning service.</li>
          </ul>
        </Sec>
        </div>
        </div>
      </main>
    </div>
  )
}
