import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { analyses } from '../../api/endpoints'
import { Button, EmptyState, ErrorState, LevelBadge, LinkButton, Select, Skeleton } from '../../components/ui'
import { KIND_LABEL, STATUS_LABEL, when } from '../../lib/format'

export default function Archive() {
  const [kind, setKind] = useState('')
  const [status, setStatus] = useState('')
  const [s, setS] = useState({ items: [], next: null, loading: true, more: false, error: null })
  useEffect(() => { document.title = 'Archive · Ambrosia' }, [])

  const load = useCallback(async (before) => {
    setS((x) => ({ ...x, loading: !before, more: !!before, error: null }))
    try {
      const r = await analyses.list({ kind, status, limit: 20, before })
      setS((x) => ({ items: before ? [...x.items, ...r.items] : r.items, next: r.next_before, loading: false, more: false, error: null }))
    } catch (error) { setS((x) => ({ ...x, loading: false, more: false, error })) }
  }, [kind, status])
  useEffect(() => { load() }, [load])

  return (
    <div className="scroll-y h-full">
      <div className="mx-auto max-w-5xl px-5 py-10">
        <h1 className="display text-4xl">Archive</h1>
        <div className="mt-6 grid max-w-md grid-cols-2 gap-3">
          <Select label="Type" value={kind} onChange={(e) => setKind(e.target.value)}><option value="">All types</option>{Object.entries(KIND_LABEL).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</Select>
          <Select label="Status" value={status} onChange={(e) => setStatus(e.target.value)}><option value="">Any status</option>{Object.entries(STATUS_LABEL).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</Select>
        </div>
        <div className="mt-8" aria-live="polite" aria-busy={s.loading}>
          {s.loading ? <div className="space-y-2">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-16" />)}</div>
            : s.error && !s.items.length ? <ErrorState error={s.error} onRetry={() => load()} title="Could not load your archive" />
              : s.items.length === 0 ? <EmptyState title={kind || status ? 'No matching analyses' : 'Your archive is empty'} action={<LinkButton to="/app">Run an analysis</LinkButton>}>{kind || status ? 'Try clearing the filters.' : 'Finished analyses are saved here with full reports.'}</EmptyState>
                : (
                  <>
                    <ul className="divide-y divide-white/[0.07] border-y border-hair">
                      {s.items.map((x) => (
                        <li key={x.id}>
                          <Link to={`/app/analyses/${x.id}`} className="grid min-h-[64px] items-center gap-2 px-2 py-3 hover:bg-white/[0.04] sm:grid-cols-[1fr_auto_auto] sm:gap-6">
                            <span className="min-w-0"><span className="block truncate">{x.title}</span><span className="block truncate text-sm text-mute">{x.headline || x.place.name}</span></span>
                            <span className="label">{KIND_LABEL[x.kind]} · {STATUS_LABEL[x.status]} · {when(x.created_at)}</span>
                            {x.level ? <LevelBadge level={x.level} /> : <span />}
                          </Link>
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
