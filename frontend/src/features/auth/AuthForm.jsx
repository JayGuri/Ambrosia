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
  account_exists: 'An account with this email already uses a password. Sign in with your email and password.',
}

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
        <form onSubmit={submit} noValidate className="mt-8 max-w-md space-y-5">
          {formError && <p role="alert" className="rounded-sm border border-sev-severe/40 bg-sev-severe/5 px-3 py-2 text-sm text-sev-severe">{formError}</p>}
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
        {providers.data?.google && (
          <div className="mt-5 max-w-md">
            <p className="label mb-3 text-center">or</p>
            <Button as="a" variant="ghost" href="/api/auth/google/start" className="w-full">Continue with Google</Button>
          </div>
        )}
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
