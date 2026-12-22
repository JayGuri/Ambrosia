import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { analyses } from '../../api/endpoints'
import { Button, EmptyState, ErrorState, Field, LevelBadge, LinkButton, Select, Skeleton } from '../../components/ui'
import { toast } from '../../app/toast'
import { KIND_LABEL, STATUS_LABEL, when } from '../../lib/format'

export default function Archive() {
  const [kind, setKind] = useState('')
  const [status, setStatus] = useState('')
  const [term, setTerm] = useState('')
  const [q, setQ] = useState('')
  const [del, setDel] = useState(null)
  useEffect(() => { const t = setTimeout(() => setQ(term.trim()), 300); return () => clearTimeout(t) }, [term])
  const [s, setS] = useState({ items: [], next: null, loading: true, more: false, error: null })
  useEffect(() => { document.title = 'Archive · Ambrosia' }, [])

  const load = useCallback(async (before) => {
    setS((x) => ({ ...x, loading: !before, more: !!before, error: null }))
    try {
      const r = await analyses.list({ kind, status, q, limit: 20, before })
      setS((x) => ({ items: before ? [...x.items, ...r.items] : r.items, next: r.next_before, loading: false, more: false, error: null }))
    } catch (error) { setS((x) => ({ ...x, loading: false, more: false, error })) }
  }, [kind, status, q])

  async function remove(x) {
    try { await analyses.remove(x.id); setS((v) => ({ ...v, items: v.items.filter((i) => i.id !== x.id) })); toast('Analysis deleted', 'success') } catch (e) { toast(e.message, 'error') } finally { setDel(null) }
  }
  useEffect(() => { load() }, [load])

  const blank = !s.loading && !s.error && !s.items.length && !kind && !status && !term && !q // nothing to search yet
  return (
    <div className="scroll-y h-full">
      <div className="mx-auto max-w-5xl px-5 py-10">
        <h1 className="display text-4xl">Archive</h1>
        {!blank && <div className="mt-6 grid max-w-2xl gap-3 sm:grid-cols-[2fr_1fr_1fr]">
          <Field label="Search" type="search" value={term} onChange={(e) => setTerm(e.target.value)} placeholder="Place or title" />
          <Select label="Type" value={kind} onChange={(e) => setKind(e.target.value)}><option value="">All types</option>{Object.entries(KIND_LABEL).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</Select>
          <Select label="Status" value={status} onChange={(e) => setStatus(e.target.value)}><option value="">Any status</option>{Object.entries(STATUS_LABEL).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</Select>
        </div>}
        <div className="mt-8" aria-live="polite" aria-busy={s.loading}>
          {s.loading ? <div className="space-y-2">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-16" />)}</div>
            : s.error && !s.items.length ? <ErrorState error={s.error} onRetry={() => load()} title="Could not load your archive" />
              : s.items.length === 0 ? <EmptyState title={kind || status || q ? 'No matching analyses' : 'Your archive is empty'} action={<div className="flex flex-wrap justify-center gap-3"><LinkButton to="/app">Run an analysis</LinkButton>{blank && <LinkButton variant="ghost" to="/app?example=larkana-2022">Try the 2022 Larkana flood</LinkButton>}</div>}>{kind || status || q ? 'Try clearing the search or filters.' : 'Finished analyses are saved here with full reports.'}</EmptyState>
                : (
                  <>
                    <ul className="divide-y divide-white/[0.07] border-y border-hair">
                      {s.items.map((x) => (
                        <li key={x.id} className="flex items-center gap-2">
                          <Link to={`/app/analyses/${x.id}`} className="grid min-h-[64px] min-w-0 flex-1 items-center grid-cols-[minmax(0,1fr)_auto] gap-x-4 gap-y-1.5 px-2 py-3 hover:bg-white/[0.04] sm:grid-cols-[minmax(0,1fr)_auto_104px] sm:gap-6">
                            <span className="col-span-2 min-w-0 sm:col-span-1"><span className="block truncate">{x.title}</span><span className="block text-sm text-mute sm:truncate">{x.headline || x.place.name}</span></span>
                            <span className="label whitespace-nowrap">{x.status !== 'succeeded' && `${STATUS_LABEL[x.status] || x.status} · `}{when(x.created_at)}</span>
                            {x.level ? <LevelBadge level={x.level} /> : <span />}
                          </Link>
                          {del === x.id
                            ? <span className="flex shrink-0 gap-1"><Button variant="danger" className="min-h-[36px] px-3" onClick={() => remove(x)}>Delete</Button><Button variant="quiet" className="min-h-[36px] px-2" onClick={() => setDel(null)} autoFocus>Keep</Button></span>
                            : <Button variant="quiet" className="min-h-[36px] shrink-0 px-2" aria-label={`Delete ${x.title}`} onClick={() => setDel(x.id)}>✕</Button>}
                        </li>
                      ))}
                    </ul>
                    {s.error && <p role="alert" className="mt-4 text-sm text-sev-severe">{s.error.message}</p>}
                    {s.next && <Button variant="ghost" className="mt-6" loading={s.more} onClick={() => load(s.next)}>Load more</Button>}
                  </>
                )}
        </div>
      </div>
    </div>
  )
}
