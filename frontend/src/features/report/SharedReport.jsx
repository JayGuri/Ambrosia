import { useEffect } from 'react'
import { Link, useParams } from 'react-router-dom'
import { shared } from '../../api/endpoints'
import { useQuery } from '../../lib/useQuery'
import { ErrorState, LevelBadge, LinkButton, Skeleton } from '../../components/ui'
import { KIND_LABEL, when } from '../../lib/format'
import { ReportBody } from './Report'
import { periodLine } from './runInfo'

/** Read-only report behind an owner's share link. Not indexed: the link is for the people it was sent to. */
export default function SharedReport() {
  const { token } = useParams()
  const q = useQuery(() => shared.get(token), [token])
  const a = q.data?.analysis
  useEffect(() => {
    document.title = `${a?.title || 'Shared report'} · Ambrosia`
    const m = Object.assign(document.createElement('meta'), { name: 'robots', content: 'noindex, nofollow' })
    document.head.append(m)
    return () => m.remove()
  }, [a])
  return (
    <div className="min-h-screen">
      <header className="border-b border-hair px-5 py-4">
        <div className="mx-auto flex max-w-4xl items-center justify-between gap-4">
          <Link to="/" className="display text-xl tracking-wide">AMBROSIA</Link>
          <LinkButton variant="ghost" to="/signup">Run your own analysis</LinkButton>
        </div>
      </header>
      <main id="main" className="mx-auto max-w-4xl space-y-8 px-5 py-10">
        {q.loading && !a && <div className="space-y-4"><Skeleton className="h-10 w-2/3" /><Skeleton className="h-40" /></div>}
        {q.error && (q.error.status === 404
          ? <ErrorState title="This link does not work" error={{ message: 'It may have been turned off by the person who shared it, or copied incompletely.' }} />
          : <ErrorState error={q.error} onRetry={q.reload} title="Could not load this report" />)}
        {a && (
          <>
            <p className="border border-hair bg-white/[0.03] px-3 py-2 text-xs text-mute">A read-only report shared by the person who ran it. Figures are as of the run date.</p>
            {(a.params?.weather || a.params?.rain || a.result?.map_from_browser) && <p role="note" className="border border-sev-moderate/40 bg-sev-moderate/5 px-3 py-2 text-sm">The {[(a.params?.weather || a.params?.rain) && 'weather', a.result?.map_from_browser && 'map data'].filter(Boolean).join(' and ')} behind this report {a.result?.map_from_browser && (a.params?.weather || a.params?.rain) ? 'were' : 'was'} supplied by that person’s browser and not verified by the server. Run your own analysis before relying on it.</p>}
            <header className="flex flex-wrap items-start justify-between gap-4">
              <div><p className="label">{KIND_LABEL[a.kind]} · {when(a.created_at)}</p><h1 className="display mt-1 text-4xl leading-tight">{a.place.name}</h1>{periodLine(a) && <p className="mt-1 text-sm text-mute">{periodLine(a)}</p>}</div>
              {a.level && <LevelBadge level={a.level} />}
            </header>
            <ReportBody a={a} fileUrl={(n) => shared.fileUrl(token, n)} />
          </>
        )}
      </main>
    </div>
  )
}
