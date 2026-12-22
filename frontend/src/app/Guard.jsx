import { useEffect } from 'react'
import { Navigate, Outlet, useLocation } from 'react-router-dom'
import { useSession } from './session'
import { ErrorState, Spinner } from '../components/ui'

export function RequireAuth() {
  const status = useSession((s) => s.status)
  const load = useSession((s) => s.load)
  const loc = useLocation()
  useEffect(() => { if (status === 'idle') load() }, [status, load])
  if (status === 'loading' || status === 'idle') return <div className="grid h-screen place-items-center text-mute" role="status"><Spinner className="h-6 w-6" /><span className="sr-only">Checking your session</span></div>
  if (status === 'offline') return <div className="grid h-screen place-items-center p-8"><ErrorState title="Ambrosia can't be reached right now" error={{ message: 'Your session is fine; the server did not answer. Check your connection and try again.' }} onRetry={load} /></div>
  if (status === 'anon') return <Navigate to={`/login?next=${encodeURIComponent(loc.pathname + loc.search)}`} replace />
  return <Outlet />
}

/** Only same-origin app paths are accepted from ?next= (prevents open redirects). */
export const safeNext = (n) => (n && /^\/(?!\/|\\)/.test(n) ? n : '/app')
