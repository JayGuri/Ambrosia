import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { billing } from '../../api/endpoints'
import { useQuery } from '../../lib/useQuery'
import { CONTACT_EMAIL } from '../../lib/format'
import { useSession } from '../../app/session'
import { Button, LinkButton, Logo, ErrorState, Skeleton, LevelScale } from '../../components/ui'
import ScrollFilm from './ScrollFilm'

const useReduced = () => {
  const [r, setR] = useState(() => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false)
  useEffect(() => {
    const m = window.matchMedia('(prefers-reduced-motion: reduce)')
    const f = () => setR(m.matches)
    m.addEventListener('change', f)
    return () => m.removeEventListener('change', f)
  }, [])
  return r
}

const TOOLS = [
  { t: 'Flood detection', d: 'Compares Sentinel-1 radar from two date windows and outlines newly inundated land, with area, radar signal strength and a confidence rating.' },
  { t: 'Flood forecast', d: 'A 7-day flood outlook for any point: how closely each day matches the onset of past floods, from a model trained on real flood events and scored against simple baselines.' },
  { t: 'District risk', d: 'Ranks sub-districts by hazard, exposure and vulnerability, with the plain-English drivers behind each score.' },
  { t: 'Lifeline access', d: 'Routes from a hub to hospitals, schools and shelters before and during a flood, and flags the ones that are cut off.' },
]
const SOURCES = [
  ['Sentinel-1 radar', 'Copernicus / ESA, via Microsoft Planetary Computer'],
  ['GloFAS river discharge', 'Copernicus Emergency Management Service, via Open-Meteo'],
  ['ERA5 reanalysis', 'ECMWF / Copernicus Climate Change Service, via Open-Meteo'],
  ['OpenStreetMap', 'Places, boundaries, roads and facilities. © OpenStreetMap contributors'],
  ['GDACS', 'Global Disaster Alert and Coordination System: flood events used as training labels'],
]

function Pricing() {
  const { data, error, loading, reload } = useQuery(() => billing.plans(), [])
  return (
    <section id="pricing" className="mx-auto max-w-6xl px-6 py-24">
      <h2 className="display text-4xl sm:text-5xl">{data && !data.enabled ? 'Free to use' : 'Plans'}</h2>
      {loading && <div className="mt-10 grid gap-4 sm:grid-cols-3">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-56" />)}</div>}
      {error && <div className="mt-8"><ErrorState error={error} onRetry={reload} title="Pricing is unavailable right now" /></div>}
      {data && (
        <>
          {/* Without billing there is nothing to buy, so only the free plan is shown. */}
          <div className="mt-10 grid gap-4 sm:grid-cols-3">
            {data.plans.filter((p) => data.enabled || !p.price_inr).map((p) => (
              <div key={p.id} className="flex flex-col border border-hair bg-ink-2 p-6">
                <h3 className="display text-3xl">{p.name}</h3>
                <p className="mt-2 font-mono text-2xl text-gold">{p.price_inr ? `₹${p.price_inr.toLocaleString()}` : 'Free'}{p.price_inr ? <span className="text-sm text-faint"> /month</span> : null}</p>
                <p className="mt-1 text-sm text-mute">{p.daily_analyses} analyses per day</p>
                <ul className="mt-5 flex-1 space-y-2 text-sm text-ivory/80">{p.features.map((f) => <li key={f} className="flex gap-2"><span aria-hidden className="text-gold">+</span>{f}</li>)}</ul>
                {p.price_inr > 0
                  ? <Button variant="ghost" className="mt-6" disabled={!data.enabled} as={data.enabled ? Link : 'button'} {...(data.enabled ? { to: '/app/account' } : {})}>{data.enabled ? 'Upgrade' : 'Billing not configured'}</Button>
                  : <LinkButton to="/signup" variant="ghost" className="mt-6">Start free</LinkButton>}
              </div>
            ))}
          </div>
        </>
      )}
    </section>
  )
}

export default function Landing() {
  const reduced = useReduced()
  const status = useSession((s) => s.status)
  useEffect(() => { document.title = 'Ambrosia: flood intelligence' }, [])
  return (
    <div>
      {/* Phones: compact mark and the account actions only; Methodology is the hero's "How it works" and Plans is below. */}
      <header className="absolute inset-x-0 top-0 z-20 flex items-center justify-between gap-3 px-4 py-5 sm:px-12">
        <span className="sm:hidden"><Logo compact /></span>
        <span className="hidden sm:block"><Logo /></span>
        <nav aria-label="Main" className="flex items-center gap-1 whitespace-nowrap text-sm">
          <Link className="hidden px-3 py-2 text-mute hover:text-ivory sm:block" to="/methodology">Methodology</Link>
          <a className="hidden px-3 py-2 text-mute hover:text-ivory sm:block" href="#pricing">Plans</a>
          {status === 'authed'
            ? <LinkButton to="/app" className="ml-2 min-h-[40px]">Open workspace</LinkButton>
            : <><Link className="px-3 py-2 text-mute hover:text-ivory" to="/login">Sign in</Link><LinkButton to="/signup" className="ml-1 min-h-[40px]">Get started</LinkButton></>}
        </nav>
      </header>
      <main id="main">
        <section className="relative grid min-h-[100svh] place-items-center overflow-hidden px-6 text-center">
          <img src="/poster.jpg" alt="" aria-hidden className="absolute inset-0 h-full w-full object-cover opacity-50" />
          <div className="absolute inset-0 bg-gradient-to-b from-ink/50 via-ink/30 to-ink" />
          <div className="relative">
            <h1 className="display text-[clamp(3.2rem,11vw,9rem)] font-light leading-none tracking-[0.3em] pl-[0.3em]">AMBROSIA</h1>
            <p className="mx-auto mt-6 max-w-xl text-lg text-ivory/80">Flood intelligence for the people who respond. Pick a place on the globe and see where the water is, which days ahead look like past floods, and who it would cut off.</p>
            <div className="mt-9 flex flex-wrap justify-center gap-3">
              <LinkButton to={status === 'authed' ? '/app' : '/signup'}>{status === 'authed' ? 'Open workspace' : 'Start free'}</LinkButton>
              <LinkButton to="/methodology" variant="ghost">How it works</LinkButton>
            </div>
            <p className="mt-14 text-xs text-faint" aria-hidden>Scroll</p>
          </div>
        </section>

        <ScrollFilm reduced={reduced} />

        <section className="mx-auto max-w-6xl px-6 pt-24" aria-labelledby="example">
          <p className="label">A real run</p>
          <h2 id="example" className="display mt-2 max-w-3xl text-4xl sm:text-5xl">Larkana, Sindh: the 2022 floods.</h2>
          <p className="mt-4 max-w-2xl text-mute">Reference period 1 to 30 June 2022, checked 25 August to 10 September 2022. Six Sentinel-1 scenes on each side, about 45 m pixels. This is the panel the tool produced, unedited.</p>
          <p className="mt-3 max-w-2xl text-sm text-faint">Results depend on the periods chosen. Run later in September, as the water receded, the same district shows far less flooding. <Link className="text-gold underline-offset-4 hover:underline" to="/methodology#limitations">Why</Link></p>
          <LinkButton to="/app?example=larkana-2022" variant="ghost" className="mt-5">Try this run</LinkButton>
          <figure className="mt-8">
            <img src="/larkana-2022.webp" width="1080" height="466" loading="lazy" className="w-full border border-hair" alt="Four radar panels of Larkana District: before, after, the change between them, and the detected flood in cyan covering large parts of the plains either side of the Indus." />
            <figcaption className="mt-2 text-xs text-faint">Contains modified Copernicus Sentinel data 2022, processed by Ambrosia.</figcaption>
          </figure>
          <dl className="mt-8 grid grid-cols-2 gap-px bg-white/[0.07] sm:grid-cols-4">
            {[['1,122 km²', 'newly flooded land'], ['23.1%', 'of observed land'], ['Severe', 'flood level'], ['−3.17 dB', 'threshold, set automatically']].map(([v, l]) => (
              <div key={l} className="bg-ink p-5"><dt className="sr-only">{l}</dt><dd><span className="block font-mono text-2xl text-gold">{v}</span><span className="text-sm text-mute">{l}</span></dd></div>
            ))}
          </dl>
        </section>

        <section className="mx-auto max-w-6xl px-6 py-24">
          <h2 className="display max-w-2xl text-4xl sm:text-5xl">Four analyses, one workspace.</h2>
          <dl className="mt-12 grid gap-px bg-white/[0.07] sm:grid-cols-2">
            {TOOLS.map((x) => (
              <div key={x.t} className="bg-ink p-8">
                <dt className="display text-3xl">{x.t}</dt>
                <dd className="mt-3 max-w-md text-mute">{x.d}</dd>
              </div>
            ))}
          </dl>
        </section>

        <section className="border-y border-hair bg-ink-2/60">
          <div className="mx-auto grid max-w-6xl gap-12 px-6 py-24 lg:grid-cols-2">
            <div>
              <h2 className="display text-4xl sm:text-5xl">One severity scale everywhere.</h2>
              <p className="mt-5 max-w-md text-mute">Detection, forecast and risk all report the same five levels, each with a label and a bar glyph so it reads without relying on colour.</p>
              <div className="mt-6"><LevelScale /></div>
            </div>
            <ol className="space-y-6">
              {['Choose a place and an analysis.', 'A job runs on live satellite and weather data. Progress is shown stage by stage.', 'Review layers on the globe, read the briefing, and keep the result in your archive.', 'Open the full report or export it as a PDF.'].map((s, i) => (
                <li key={i} className="flex gap-5"><span className="font-mono text-gold">{i + 1}</span><span className="text-ivory/85">{s}</span></li>
              ))}
            </ol>
          </div>
        </section>

        <section className="mx-auto max-w-6xl px-6 py-24">
          <h2 className="display text-4xl sm:text-5xl">Where the data comes from</h2>
          <p className="mt-4 max-w-xl text-mute">Every figure is computed from public data at run time. Nothing is simulated, and when a provider is down you get the failure and a retry, not invented numbers.</p>
          <ul className="mt-10 divide-y divide-white/[0.07] border-y border-hair">
            {SOURCES.map(([a, b]) => (
              <li key={a} className="grid gap-1 py-4 sm:grid-cols-[260px_1fr]"><span className="text-ivory">{a}</span><span className="text-sm text-mute">{b}</span></li>
            ))}
          </ul>
          <Link to="/methodology" className="mt-6 inline-block text-gold underline-offset-4 hover:underline">Read the methodology and model card</Link>
        </section>

        <Pricing />
      </main>
      <footer className="border-t border-hair px-6 py-10 text-sm text-faint">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-4">
          <Logo />
          <p>Decision support, not an official warning. Always follow local authorities.</p>
          <nav aria-label="Footer" className="flex flex-wrap gap-4"><Link to="/methodology" className="hover:text-ivory">Methodology</Link><Link to="/methodology#data" className="hover:text-ivory">Data sources</Link><Link to="/privacy" className="hover:text-ivory">Privacy</Link><Link to="/terms" className="hover:text-ivory">Terms</Link>{CONTACT_EMAIL && <a href={`mailto:${CONTACT_EMAIL}`} className="hover:text-ivory">Contact</a>}<Link to="/login" className="hover:text-ivory">Sign in</Link></nav>
        </div>
      </footer>
    </div>
  )
}
