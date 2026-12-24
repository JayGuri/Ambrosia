import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { auth } from '../../api/endpoints'
import { useSession } from '../../app/session'
import { Button, Field, Logo } from '../../components/ui'
import { useQuery } from '../../lib/useQuery'
import { CONTACT_EMAIL } from '../../lib/format'

const Shell = ({ title, children }) => (
  <main id="main" className="mx-auto flex min-h-screen max-w-md flex-col justify-center px-6 py-12">
    <Logo className="mb-12" />
    <h1 className="display text-4xl">{title}</h1>
    {children}
  </main>
)

/** What to do about a forgotten password on a site that cannot send email. */
export const NoResetEmail = () => (CONTACT_EMAIL
  ? <>Email <a className="text-mute underline" href={`mailto:${CONTACT_EMAIL}`}>{CONTACT_EMAIL}</a> from the address you signed up with.</>
  : 'Reset by email is not set up on this site, so ask whoever runs it.')

export function ForgotPassword() {
  const providers = useQuery(() => auth.providers(), [])
  const [email, setEmail] = useState('')
  const [state, setState] = useState({ busy: false, sent: false, error: '' })
  useEffect(() => { document.title = 'Reset password · Ambrosia' }, [])
  async function submit(e) {
    e.preventDefault()
    if (!/^\S+@\S+\.\S+$/.test(email.trim())) return setState({ busy: false, sent: false, error: 'Enter a valid email address.' })
    setState({ busy: true, sent: false, error: '' })
    try { await auth.resetRequest(email.trim()); setState({ busy: false, sent: true, error: '' }) }
    catch (err) { setState({ busy: false, sent: false, error: err.message }) }
  }
  return (
    <Shell title="Reset your password">
      {providers.loading ? <p role="status" className="mt-6 text-sm text-mute">Loading…</p> : providers.data?.password_reset === false ? (
        <p className="mt-6 text-sm text-mute">This site cannot send reset links. <NoResetEmail /></p>
      ) : state.sent ? (
        <p role="status" className="mt-4 text-mute">If an account uses <strong className="text-ivory">{email.trim()}</strong>, we have sent it a link to set a new password. It works once, for 60 minutes. Check spam if it does not arrive in a few minutes.</p>
      ) : (
        <form onSubmit={submit} noValidate className="mt-6 space-y-5">
          <p className="text-sm text-mute">Enter the email you signed up with. We will email you a link to set a new password.</p>
          <Field label="Email" type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} error={state.error} />
          <Button type="submit" loading={state.busy} className="w-full">Email me a link</Button>
        </form>
      )}
      <p className="mt-8 text-sm text-mute"><Link to="/login" className="text-gold underline-offset-4 hover:underline">Back to sign in</Link></p>
    </Shell>
  )
}

export function ResetPassword() {
  // The token travels in the URL fragment, which browsers never send to servers or in the Referer header.
  const [token] = useState(() => new URLSearchParams(window.location.hash.slice(1)).get('token') || '')
  const [pw, setPw] = useState('')
  const [state, setState] = useState({ busy: false, error: '' })
  const setUser = useSession((s) => s.setUser)
  const nav = useNavigate()
  useEffect(() => { document.title = 'Set a new password · Ambrosia'; if (window.location.hash) window.history.replaceState(null, '', window.location.pathname) }, [])
  async function submit(e) {
    e.preventDefault()
    if (pw.length < 10) return setState({ busy: false, error: 'At least 10 characters.' })
    setState({ busy: true, error: '' })
    try { const { user } = await auth.resetConfirm({ token, new_password: pw }); setUser(user); nav('/app', { replace: true }) }
    catch (err) { setState({ busy: false, error: err.fields?.new_password || err.message }) }
  }
  if (!token) return (
    <Shell title="This link is incomplete">
      <p className="mt-4 text-mute">Open the link from the email again, or ask for a new one.</p>
      <p className="mt-8 text-sm"><Link to="/forgot-password" className="text-gold underline-offset-4 hover:underline">Ask for a new link</Link></p>
    </Shell>
  )
  return (
    <Shell title="Set a new password">
      <form onSubmit={submit} noValidate className="mt-6 space-y-5">
        <Field label="New password" type="password" autoComplete="new-password" value={pw} onChange={(e) => setPw(e.target.value)} error={state.error} hint="At least 10 characters. Every other device will be signed out." />
        <Button type="submit" loading={state.busy} className="w-full">Set password and sign in</Button>
      </form>
      {state.error && /expired|invalid/i.test(state.error) && <p className="mt-6 text-sm"><Link to="/forgot-password" className="text-gold underline-offset-4 hover:underline">Ask for a new link</Link></p>}
    </Shell>
  )
}
