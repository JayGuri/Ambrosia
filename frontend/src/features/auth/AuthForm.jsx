import { useState } from 'react'
import { useNavigate, useSearchParams, Link } from 'react-router-dom'
import { useQuery } from '../../lib/useQuery'
import { auth } from '../../api/endpoints'
import { ApiError } from '../../api/client'
import { useSession } from '../../app/session'
import { safeNext } from '../../app/Guard'
import { Button, Field, Logo } from '../../components/ui'
import { validateAuth } from './validate'
import { CONTACT_EMAIL } from '../../lib/format'

const OAUTH_ERRORS = {
  oauth_failed: 'Google sign-in did not complete. Try again or use email.',
  account_exists: 'An account with this email already uses a password. Sign in with your email and password below.',
}

const GoogleMark = () => (
  <svg viewBox="0 0 48 48" className="h-[18px] w-[18px] shrink-0" aria-hidden>
    <path fill="#EA4335" d="M24 9.5c3.54 0 6.71 1.22 9.21 3.6l6.85-6.85C35.9 2.38 30.47 0 24 0 14.62 0 6.51 5.38 2.56 13.22l7.98 6.19C12.43 13.72 17.74 9.5 24 9.5z" />
    <path fill="#4285F4" d="M46.98 24.55c0-1.57-.15-3.09-.38-4.55H24v9.02h12.94c-.58 2.96-2.26 5.48-4.78 7.18l7.73 6c4.51-4.18 7.09-10.36 7.09-17.65z" />
    <path fill="#FBBC05" d="M10.53 28.59c-.48-1.45-.76-2.99-.76-4.59s.27-3.14.76-4.59l-7.98-6.19C.92 16.46 0 20.12 0 24c0 3.88.92 7.54 2.56 10.78l7.97-6.19z" />
    <path fill="#34A853" d="M24 48c6.48 0 11.93-2.13 15.89-5.81l-7.73-6c-2.15 1.45-4.92 2.3-8.16 2.3-6.26 0-11.57-4.22-13.47-9.91l-7.98 6.19C6.51 42.62 14.62 48 24 48z" />
  </svg>
)

export default function AuthForm({ mode }) {
  const signup = mode === 'signup'
  const [params] = useSearchParams()
  const next = safeNext(params.get('next'))
  const nav = useNavigate()
  const setUser = useSession((s) => s.setUser)
  const providers = useQuery(() => auth.providers(), [])
  const [v, setV] = useState({ name: '', email: '', password: '' })
  const [errors, setErrors] = useState({})
  const [formError, setFormError] = useState(
    OAUTH_ERRORS[params.get('error')] || '',
  )
  const [busy, setBusy] = useState(false)
  const set = (k) => (e) => setV((s) => ({ ...s, [k]: e.target.value }))
  const blur = (k) => () => setErrors((s) => ({ ...s, [k]: validateAuth(v, mode)[k] }))

  async function submit(e) {
    e.preventDefault()
    const errs = validateAuth(v, mode)
    setErrors(errs); setFormError('')
    if (Object.keys(errs).length) return
    setBusy(true)
    try {
      const body = { email: v.email.trim(), password: v.password, ...(signup && v.name.trim() ? { name: v.name.trim() } : {}) }
      const { user } = await (signup ? auth.signup(body) : auth.login(body))
      setUser(user)
      nav(next, { replace: true })
    } catch (err) {
      if (err instanceof ApiError && err.fields) setErrors(err.fields)
      else setFormError(err.message)
    } finally { setBusy(false) }
  }

  return (
    <main id="main" className="grid min-h-screen lg:grid-cols-[1fr_minmax(420px,520px)]">
      <aside className="relative hidden overflow-hidden border-r border-hair lg:block" aria-hidden>
        <img src="/poster.jpg" alt="" className="absolute inset-0 h-full w-full object-cover opacity-60" />
        <div className="absolute inset-0 bg-gradient-to-t from-ink via-ink/40 to-ink/70" />
        <p className="display absolute bottom-14 left-12 max-w-md text-4xl leading-tight">See where the water is, and who it cuts off.</p>
      </aside>
      <section className="flex flex-col justify-center px-6 py-12 sm:px-14">
        <Logo className="mb-12" />
        <h1 className="display text-4xl">{signup ? 'Create your account' : 'Sign in'}</h1>
        <p className="mt-2 text-sm text-mute">{signup ? 'Free plan includes daily analyses. No card needed.' : 'Welcome back to the workspace.'}</p>
        {formError && <p role="alert" className="mt-6 max-w-md rounded-sm border border-sev-severe/40 bg-sev-severe/5 px-3 py-2 text-sm text-sev-severe">{formError}</p>}
        {/* Space is held while the server answers, so the fields don't jump under someone's cursor. */}
        {(providers.loading || providers.data?.google) && (
          <div className={`mt-8 max-w-md ${providers.data?.google ? '' : 'invisible'}`}>
            <Button as="a" variant="ghost" href={`/api/auth/google/start?next=${encodeURIComponent(next)}`} className="w-full gap-3"><GoogleMark />Continue with Google</Button>
            <p className="mt-6 flex items-center gap-4 text-sm text-faint before:h-px before:flex-1 before:bg-white/10 after:h-px after:flex-1 after:bg-white/10">or use your email</p>
          </div>
        )}
        <form onSubmit={submit} noValidate className="mt-6 max-w-md space-y-5">
          {signup && <Field label="Name (optional)" autoComplete="name" value={v.name} onChange={set('name')} error={errors.name} />}
          <Field label="Email" type="email" autoComplete="email" value={v.email} onChange={set('email')} onBlur={blur('email')} error={errors.email} />
          <Field label="Password" type="password" autoComplete={signup ? 'new-password' : 'current-password'} value={v.password}
            onChange={set('password')} onBlur={blur('password')} error={errors.password} hint={signup ? 'At least 10 characters.' : undefined} />
          {!signup && providers.data?.password_reset && <p className="-mt-2 text-right text-sm"><Link to="/forgot-password" className="text-mute underline-offset-4 hover:text-ivory hover:underline">Forgot password?</Link></p>}
          {!signup && providers.data && !providers.data.password_reset && (
            <p className="-mt-2 text-sm text-faint">Forgot your password? {CONTACT_EMAIL
              ? <>Email <a className="text-mute underline" href={`mailto:${CONTACT_EMAIL}`}>{CONTACT_EMAIL}</a> from the address you signed up with.</>
              : 'Reset by email is not set up on this site, so ask whoever runs it.'}</p>
          )}
          <Button type="submit" loading={busy} className="w-full">{signup ? 'Create account' : 'Sign in'}</Button>
          {signup && <p className="text-xs text-faint">By creating an account you agree to the <Link to="/terms" className="underline hover:text-ivory">terms</Link> and <Link to="/privacy" className="underline hover:text-ivory">privacy notice</Link>.</p>}
        </form>
        <p className="mt-8 text-sm text-mute">
          {signup ? 'Already registered? ' : 'New to Ambrosia? '}
          <Link className="text-gold underline-offset-4 hover:underline" to={`${signup ? '/login' : '/signup'}${params.get('next') ? `?next=${encodeURIComponent(params.get('next'))}` : ''}`}>
            {signup ? 'Sign in' : 'Create an account'}
          </Link>
        </p>
      </section>
    </main>
  )
}
