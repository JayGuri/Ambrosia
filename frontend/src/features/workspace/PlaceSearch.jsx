import { useEffect, useId, useRef, useState } from 'react'
import { places } from '../../api/endpoints'
import { Spinner } from '../../components/ui'

export default function PlaceSearch({ onPick, value }) {
  const id = useId()
  const [q, setQ] = useState(value?.name || '')
  const [state, setState] = useState({ items: [], loading: false, error: null, searched: false })
  const [open, setOpen] = useState(false)
  const [hi, setHi] = useState(0)
  const skip = useRef(false)

  useEffect(() => { if (value?.name) { skip.current = true; setQ(value.name) } }, [value])
  useEffect(() => {
    if (skip.current) { skip.current = false; return }
    const term = q.trim()
    if (term.length < 2) { setState({ items: [], loading: false, error: null, searched: false }); return }
    const ctl = new AbortController()
    setState({ items: [], loading: true, error: null, searched: false }) // never show the previous term's results
    const t = setTimeout(() => {
      places.search(term, ctl.signal).then(
        (r) => { setState({ items: r.items, loading: false, error: null, searched: true }); setHi(0); setOpen(true) },
        (e) => e.name !== 'AbortError' && setState({ items: [], loading: false, error: e, searched: true }),
      )
    }, 300)
    return () => { clearTimeout(t); ctl.abort() }
  }, [q])

  const latest = useRef(0)
  const [boxed, setBoxed] = useState(false)
  async function pick(p) {
    setOpen(false); skip.current = true; setQ(p.name)
    const turn = ++latest.current
    setBoxed(false)
    let full = null
    if (!p.boundary && p.osm_type && p.osm_id) {
      // Search results carry a box only. Fetch the real outline, but never hold the person up for it.
      setState((s) => ({ ...s, loading: true }))
      full = await places.lookup(p, AbortSignal.timeout(6000)).then((r) => r.place, () => null)
      if (turn !== latest.current) return // they picked, typed or cleared something else meanwhile
      setState((s) => ({ ...s, loading: false }))
      setBoxed(!full && p.osm_type === 'relation')
    }
    // Keep the name they clicked; take the outline, box and area.
    onPick(full ? { ...p, bbox: full.bbox, boundary: full.boundary, area_km2: full.area_km2 } : p)
  }
  const onKey = (e) => {
    if (e.key === 'ArrowDown') { e.preventDefault(); setOpen(true); setHi((h) => Math.min(h + 1, state.items.length - 1)) }
    else if (e.key === 'ArrowUp') { e.preventDefault(); setHi((h) => Math.max(h - 1, 0)) }
    else if (e.key === 'Enter' && open && state.items[hi]) { e.preventDefault(); pick(state.items[hi]) }
    else if (e.key === 'Escape') setOpen(false)
  }
  const showList = open && (state.searched || state.loading) && q.trim().length >= 2
  const clear = () => { latest.current++; setBoxed(false); skip.current = true; setQ(''); setState({ items: [], loading: false, error: null, searched: false }); onPick(null) }
  return (
    <div className="relative">
      <label htmlFor={id} className="sr-only">Search for a place</label>
      <div className="relative">
        <input id={id} role="combobox" aria-expanded={showList} aria-controls={`${id}-l`} aria-autocomplete="list"
          aria-activedescendant={showList && state.items[hi] ? `${id}-o${hi}` : undefined}
          value={q} onChange={(e) => { latest.current++; setBoxed(false); setQ(e.target.value); setOpen(true) }} onKeyDown={onKey} onFocus={() => setOpen(true)} onBlur={() => setTimeout(() => setOpen(false), 150)}
          placeholder="Search a city, district or river" autoComplete="off"
          className="min-h-[44px] w-full rounded-sm border border-hair bg-ink-3 pl-3 pr-9 text-sm text-ivory placeholder:text-faint" />
        {state.loading ? <Spinner className="absolute right-3 top-3.5 text-mute" />
          : q && <button type="button" aria-label="Clear place" onClick={clear} className="absolute right-1 top-1 grid size-9 place-items-center text-mute hover:text-ivory">×</button>}
      </div>
      {boxed && <p role="status" className="mt-2 text-xs text-mute">The exact outline could not be loaded, so analyses will cover the whole box around this place. Pick it again to retry.</p>}
      {showList && (
        <ul id={`${id}-l`} role="listbox" className="panel absolute z-20 mt-1 max-h-64 w-full overflow-auto">
          {state.loading ? <li className="px-3 py-3 text-sm text-mute">Searching…</li>
            : state.error ? <li className="px-3 py-3 text-sm text-sev-severe" role="alert">{state.error.message}</li>
            : state.items.length === 0 ? <li className="px-3 py-3 text-sm text-mute">No places match “{q.trim()}”.</li>
              : state.items.map((p, i) => (
                <li key={`${p.osm_type}${p.osm_id}${i}`} id={`${id}-o${i}`} role="option" aria-selected={i === hi}
                  onMouseDown={(e) => { e.preventDefault(); pick(p) }} onMouseEnter={() => setHi(i)}
                  className={`cursor-pointer px-3 py-2 ${i === hi ? 'bg-white/10' : ''}`}>
                  <div className="flex items-baseline justify-between gap-2"><span className="min-w-0 truncate text-sm text-ivory">{p.name}{p.display_name?.includes(',') && <span className="text-mute"> · {p.display_name.split(',').pop().trim()}</span>}</span><span className="shrink-0 text-xs text-mute"><span className="capitalize">{(p.kind || 'place').replace('_', ' ')}</span>{p.area_km2 ? ` · ${Math.max(1, Math.round(p.area_km2)).toLocaleString()} km²` : ''}</span></div>
                  <div className="truncate text-xs text-faint">{p.display_name}</div>
                </li>
              ))}
        </ul>
      )}
    </div>
  )
}
