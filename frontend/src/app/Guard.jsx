import { useEffect, useState } from 'react'
import { Navigate, Outlet, useLocation } from 'react-router-dom'
import { useSession } from './session'
import { ErrorState, Spinner } from '../components/ui'

export function RequireAuth() {
  const status = useSession((s) => s.status)
  const load = useSession((s) => s.load)
  const loc = useLocation()
  const left = useSession((s) => s.left)
  useEffect(() => { if (status === 'idle') load() }, [status, load])
  useEffect(() => () => useSession.setState({ left: false }), []) // applies once: the next visit to /app asks to sign in
  if (status === 'loading' || status === 'idle') return <Waking />
  if (status === 'offline') return <div className="grid h-screen place-items-center p-8"><ErrorState title="Ambrosia can't be reached right now" error={{ message: 'Your session is fine; the server did not answer. Check your connection and try again.' }} onRetry={load} /></div>
  if (status === 'anon') return <Navigate to={left ? '/' : `/login?next=${encodeURIComponent(loc.pathname + loc.search)}`} replace />
  return <Outlet />
}

/** Free hosting sleeps when idle; the first request can take most of a minute, so say so instead of spinning. */
function Waking() {
  const [slow, setSlow] = useState(false)
  useEffect(() => { const t = setTimeout(() => setSlow(true), 4000); return () => clearTimeout(t) }, [])
  return (
    <div className="grid h-screen place-items-center p-8 text-center text-mute" role="status">
      <div>
        <Spinner className="mx-auto h-6 w-6" />
        <p className={slow ? 'mt-4 max-w-xs text-sm' : 'sr-only'}>{slow ? 'Starting the server. After a quiet spell this can take up to a minute.' : 'Checking your session'}</p>
      </div>
    </div>
  )
}

/** Only same-origin app paths are accepted from ?next= (prevents open redirects). */
export const safeNext = (n) => (n && /^\/(?!\/|\\)/.test(n) ? n : '/app')
