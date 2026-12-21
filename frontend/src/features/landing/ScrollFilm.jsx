import { useEffect, useRef, useState } from 'react'

const N = 120
const url = (i) => `/frames/f${String(i + 1).padStart(3, '0')}.webp`
const BEATS = [
  { at: 0.0, title: 'Water moves fast.', body: 'Floods can cut a district off in hours. Responders need the picture while there is still time to act.' },
  { at: 0.34, title: 'The satellite sees through cloud.', body: 'Sentinel-1 radar measures the ground day or night. We compare two windows and map where water newly appeared.' },
  { at: 0.68, title: 'From orbit to decision.', body: 'Detection, a 7-day forecast, district ranking and road access, in one workspace.' },
]

/** Scroll-driven Earth film. Poster is shown instantly; frames stream in coarse-to-fine. */
export default function ScrollFilm({ reduced }) {
  const wrap = useRef(null)
  const canvas = useRef(null)
  const frames = useRef(new Array(N).fill(null))
  const target = useRef(0)
  const shown = useRef(-1)
  const [beat, setBeat] = useState(0)
  const [loaded, setLoaded] = useState(0)

  useEffect(() => {
    if (reduced) return
    let dead = false
    // order: every 8th, then every 4th, 2nd, rest: usable at any point of the download
    const order = []
    const seen = new Set()
    for (const step of [8, 4, 2, 1]) for (let i = 0; i < N; i += step) if (!seen.has(i)) { seen.add(i); order.push(i) }
    let cursor = 0, count = 0
    const next = () => {
      if (dead || cursor >= order.length) return
      const i = order[cursor++]
      const img = new Image()
      img.decoding = 'async'
      img.onload = () => { frames.current[i] = img; count++; if (count % 10 === 0 || count === N) setLoaded(count); draw(true); next() }
      img.onerror = next
      img.src = url(i)
    }
    for (let k = 0; k < 4; k++) next()
    return () => { dead = true }
  }, [reduced])

  function draw(force) {
    const c = canvas.current
    if (!c) return
    const want = Math.round(target.current * (N - 1))
    let i = want
    while (i >= 0 && !frames.current[i]) i--
    if (i < 0) { i = want; while (i < N && !frames.current[i]) i++ }
    if (i >= N || (i === shown.current && !force)) return
    const img = frames.current[i]
    if (c.width !== img.naturalWidth) { c.width = img.naturalWidth; c.height = img.naturalHeight }
    c.getContext('2d').drawImage(img, 0, 0)
    shown.current = i
  }

  useEffect(() => {
    if (reduced) return
    let raf, cur = 0
    const onScroll = () => {
      const r = wrap.current.getBoundingClientRect()
      const p = Math.min(1, Math.max(0, -r.top / (r.height - window.innerHeight)))
      target.current = p
      setBeat((b) => { const nb = BEATS.reduce((a, x, k) => (p >= x.at ? k : a), 0); return nb === b ? b : nb })
    }
    const loop = () => { cur += (target.current - cur) * 0.12; const t = target.current; target.current = cur; draw(); target.current = t; raf = requestAnimationFrame(loop) }
    onScroll()
    window.addEventListener('scroll', onScroll, { passive: true })
    raf = requestAnimationFrame(loop)
    return () => { window.removeEventListener('scroll', onScroll); cancelAnimationFrame(raf) }
  }, [reduced])

  if (reduced) {
    return (
      <section aria-label="Earth from orbit" className="relative">
        <img src="/poster.jpg" alt="Earth from orbit with river systems visible" className="h-[70vh] w-full object-cover" />
        <div className="absolute inset-0 bg-gradient-to-t from-ink to-transparent" />
        <p className="display absolute bottom-10 left-6 max-w-xl text-3xl sm:left-16 sm:text-5xl">{BEATS[2].title}</p>
      </section>
    )
  }
  return (
    <section ref={wrap} aria-label="Earth from orbit" className="relative h-[360vh]">
      <div className="sticky top-0 h-screen overflow-hidden bg-ink">
        <img src="/poster.jpg" alt="" aria-hidden className="absolute inset-0 h-full w-full object-cover" />
        <canvas ref={canvas} aria-hidden className="absolute inset-0 h-full w-full object-cover" />
        <div className="absolute inset-0 bg-gradient-to-r from-ink/80 via-ink/20 to-transparent" />
        <div className="absolute inset-x-0 bottom-0 h-40 bg-gradient-to-t from-ink to-transparent" />
        <div className="absolute inset-0 flex items-end px-6 pb-24 sm:px-16 sm:pb-32">
          <div key={beat} className="max-w-xl" style={{ animation: 'fadein .5s ease both' }} aria-live="polite">
            <h2 className="display text-4xl sm:text-6xl">{BEATS[beat].title}</h2>
            <p className="mt-4 max-w-md text-mute">{BEATS[beat].body}</p>
          </div>
        </div>
        {loaded < N && <div className="absolute bottom-4 right-4 h-0.5 w-24 bg-white/10" aria-hidden><div className="h-full bg-gold/70" style={{ width: `${(loaded / N) * 100}%` }} /></div>}
      </div>
      <style>{'@keyframes fadein{from{opacity:0;transform:translateY(10px)}to{opacity:1;transform:none}}'}</style>
    </section>
  )
}
