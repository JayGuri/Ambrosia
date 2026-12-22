import { lazy, Suspense, useEffect } from 'react'
import { BrowserRouter, Route, Routes, Outlet } from 'react-router-dom'
import { useSession, hasHint } from './session'
import { RequireAuth } from './Guard'
import { AppNav } from './AppNav'
import { Toaster, LinkButton, Spinner } from '../components/ui'
import Landing from '../features/landing/Landing'
import { Login, Signup } from '../features/auth/AuthPages'
import { ForgotPassword, ResetPassword } from '../features/auth/ResetPages'
const Privacy = lazy(() => import('../features/legal/Legal').then((m) => ({ default: m.Privacy })))
const Terms = lazy(() => import('../features/legal/Legal').then((m) => ({ default: m.Terms })))

const Workspace = lazy(() => import('../features/workspace/Workspace'))
const Archive = lazy(() => import('../features/archive/Archive'))
const Report = lazy(() => import('../features/report/Report'))
const SharedReport = lazy(() => import('../features/report/SharedReport'))
const Account = lazy(() => import('../features/account/Account'))
const Methodology = lazy(() => import('../features/methodology/Methodology'))

const Fallback = () => <div className="grid min-h-[40vh] flex-1 place-items-center text-mute" role="status"><Spinner className="h-6 w-6" /><span className="sr-only">Loading</span></div>

function AppShell() {
  return (
    <div className="flex h-[100dvh] flex-col">
      <AppNav />
      <main id="main" className="relative min-h-0 flex-1"><Suspense fallback={<Fallback />}><Outlet /></Suspense></main>
    </div>
  )
}
function NotFound() {
  useEffect(() => {
    document.title = 'Page not found · Ambrosia'
    const m = Object.assign(document.createElement('meta'), { name: 'robots', content: 'noindex' })
    document.head.append(m)
    return () => m.remove()
  }, [])
  return (
  <main id="main" className="grid min-h-screen place-items-center px-6 text-center">
    <div>
      <p className="label">Error 404</p>
      <h1 className="display mt-3 text-6xl">Off the map</h1>
      <p className="mx-auto mt-3 max-w-sm text-mute">That page does not exist or has moved.</p>
      <LinkButton to="/" className="mt-7">Back to Ambrosia</LinkButton>
    </div>
  </main>
  )
}

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/" element={<Landing />} />
      <Route path="/methodology" element={<Suspense fallback={<Fallback />}><Methodology /></Suspense>} />
      <Route path="/login" element={<Login />} />
      <Route path="/signup" element={<Signup />} />
      <Route path="/forgot-password" element={<ForgotPassword />} />
      <Route path="/reset-password" element={<ResetPassword />} />
      <Route path="/privacy" element={<Suspense fallback={<Fallback />}><Privacy /></Suspense>} />
      <Route path="/terms" element={<Suspense fallback={<Fallback />}><Terms /></Suspense>} />
      <Route path="/s/:token" element={<Suspense fallback={<Fallback />}><SharedReport /></Suspense>} />
      <Route path="/app" element={<RequireAuth />}>
        <Route element={<AppShell />}>
          <Route index element={<Workspace />} />
          <Route path="archive" element={<Archive />} />
          <Route path="analyses/:id" element={<Report />} />
          <Route path="account" element={<Account />} />
        </Route>
      </Route>
      <Route path="*" element={<NotFound />} />
    </Routes>
  )
}

export default function App() {
  const load = useSession((s) => s.load)
  useEffect(() => { if (hasHint() || window.location.pathname.startsWith('/app')) load() }, [load])
  return (
    <BrowserRouter>
      <a href="#main" className="skip">Skip to content</a>
      <AppRoutes />
      <Toaster />
    </BrowserRouter>
  )
}
