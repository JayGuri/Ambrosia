import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { auth, billing } from '../../api/endpoints'
import { useSession } from '../../app/session'
import { useQuery } from '../../lib/useQuery'
import { Button, ErrorState, Field, Skeleton } from '../../components/ui'
import { toast } from '../../app/toast'
import { when } from '../../lib/format'

const loadRazorpay = () => new Promise((res, rej) => {
  if (window.Razorpay) return res()
  const s = document.createElement('script')
  s.src = 'https://checkout.razorpay.com/v1/checkout.js'
  s.onload = res
  s.onerror = () => rej(new Error('Could not load the payment window. Check your connection and retry.'))
  document.head.appendChild(s)
})

function Security({ user }) {
  const setUser = useSession((s) => s.setUser)
  const nav = useNavigate()
  const [v, setV] = useState({ current_password: '', new_password: '' })
  const [err, setErr] = useState({})
  const [busy, setBusy] = useState('')
  const hasPw = user.has_password ?? user.auth_provider !== 'google'
  async function change(e) {
    e.preventDefault(); setErr({})
    if (v.new_password.length < 10) return setErr({ new_password: 'At least 10 characters.' })
    setBusy('pw')
    try { const r = await auth.changePassword(v); setUser(r.user); setV({ current_password: '', new_password: '' }); toast('Password changed. Other devices are signed out.', 'success') }
    catch (x) { setErr(x.fields || { form: x.message }) } finally { setBusy('') }
  }
  async function everywhere() {
    setBusy('all')
    try { await auth.logoutAll(); setUser(null); toast('Signed out on every device', 'success'); nav('/login') } catch (x) { toast(x.message, 'error'); setBusy('') }
  }
  return (
    <section aria-labelledby="sec">
      <h2 id="sec" className="display text-2xl">Security</h2>
      {!hasPw ? <p className="mt-4 max-w-md text-sm text-mute">You sign in with Google. To add a password as well, sign out and use “Forgot password” on the sign-in page: we email you a link, which proves the address is yours.</p> : (
      <form onSubmit={change} noValidate className="mt-4 max-w-md space-y-4">
        {hasPw && <Field label="Current password" type="password" autoComplete="current-password" value={v.current_password} onChange={(e) => setV({ ...v, current_password: e.target.value })} error={err.current_password} />}
        <Field label="New password" type="password" autoComplete="new-password" value={v.new_password} onChange={(e) => setV({ ...v, new_password: e.target.value })} error={err.new_password} hint="At least 10 characters. Changing it signs out your other devices." />
        {err.form && <p role="alert" className="text-sm text-sev-severe">{err.form}</p>}
        <Button type="submit" variant="ghost" loading={busy === 'pw'} disabled={!v.new_password}>Change password</Button>
      </form>)}
      <div className="mt-6 max-w-md border-t border-hair pt-5">
        <p className="text-sm text-mute">Lost a phone or used a shared computer? End every session, including this one.</p>
        <Button variant="ghost" className="mt-3" loading={busy === 'all'} onClick={everywhere}>Sign out everywhere</Button>
      </div>
    </section>
  )
}

function YourData({ user }) {
  const setUser = useSession((s) => s.setUser)
  const nav = useNavigate()
  const [open, setOpen] = useState(false)
  const [confirm, setConfirm] = useState('')
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const hasPw = user.has_password ?? user.auth_provider !== 'google'
  async function del(e) {
    e.preventDefault(); setErr(''); setBusy(true)
    try { await auth.deleteAccount(hasPw ? { password: confirm } : { confirm_email: confirm }); setUser(null); toast('Your account and analyses were deleted', 'success'); nav('/') }
    catch (x) { setErr(x.fields?.password || x.fields?.confirm_email || x.message); setBusy(false) }
  }
  return (
    <section aria-labelledby="data">
      <h2 id="data" className="display text-2xl">Your data</h2>
      <p className="mt-3 max-w-xl text-sm text-mute">Download everything stored about your account: profile, plan and every analysis with its inputs and results, as JSON.</p>
      <Button as="a" variant="ghost" className="mt-3" href={auth.exportUrl} download="ambrosia-my-data.json">Download my data</Button>
      <div className="mt-8 max-w-md border border-sev-severe/30 p-4">
        <h3 className="font-medium">Delete account</h3>
        <p className="mt-1 text-sm text-mute">Deletes your account, every analysis and every file, and turns off your share links. This cannot be undone.</p>
        {!open ? <Button variant="danger" className="mt-3" onClick={() => setOpen(true)}>Delete my account…</Button> : (
          <form onSubmit={del} noValidate className="mt-3 space-y-3">
            <Field label={hasPw ? 'Enter your password to confirm' : `Type ${user.email} to confirm`} type={hasPw ? 'password' : 'text'} autoComplete={hasPw ? 'current-password' : 'off'} value={confirm} onChange={(e) => setConfirm(e.target.value)} error={err} />
            <div className="flex gap-2"><Button type="submit" variant="danger" loading={busy} disabled={!confirm}>Delete permanently</Button><Button type="button" variant="ghost" onClick={() => { setOpen(false); setConfirm(''); setErr('') }}>Cancel</Button></div>
          </form>
        )}
      </div>
    </section>
  )
}

export default function Account() {
  const { user, setUser } = useSession()
  const plans = useQuery(() => billing.plans(), [])
  const [name, setName] = useState(user?.name || '')
  const [saving, setSaving] = useState(false)
  const [nameErr, setNameErr] = useState('')
  const [paying, setPaying] = useState('')
  useEffect(() => { document.title = 'Account · Ambrosia' }, [])

  async function save(e) {
    e.preventDefault(); setNameErr(''); setSaving(true)
    try { const r = await auth.update(name.trim()); setUser(r.user); toast('Profile saved', 'success') }
    catch (err) { setNameErr(err.fields?.name || err.message) } finally { setSaving(false) }
  }
  async function upgrade(plan) {
    setPaying(plan)
    try {
      const [order] = await Promise.all([billing.order(plan), loadRazorpay()])
      await new Promise((resolve, reject) => {
        const rz = new window.Razorpay({
          key: order.key_id, amount: order.amount, currency: order.currency, order_id: order.order_id, name: 'Ambrosia', description: `${plan} plan`,
          prefill: { email: user.email, name: user.name || undefined }, theme: { color: '#F2D16D' },
          handler: async (resp) => { try { const r = await billing.verify(resp); setUser(r.user); toast('Plan upgraded', 'success'); resolve() } catch (e) { reject(e) } },
          modal: { ondismiss: () => resolve() },
        })
        rz.on?.('payment.failed', () => reject(new Error('Payment failed. Your plan has not changed.')))
        rz.open()
      })
    } catch (e) { toast(e.message, 'error') } finally { setPaying('') }
  }
  const u = user?.usage
  const used = u ? Math.min(100, (u.analyses_today / Math.max(1, u.daily_limit)) * 100) : 0
  return (
    <div className="scroll-y h-full">
      <div className="mx-auto max-w-3xl space-y-12 px-5 py-10">
        <h1 className="display text-4xl">Account</h1>
        <section aria-labelledby="p">
          <h2 id="p" className="display text-2xl">Profile</h2>
          <form onSubmit={save} className="mt-4 max-w-md space-y-4">
            <Field label="Email" value={user.email} readOnly hint={`Signed in with ${user.auth_provider === 'google' ? 'Google' : 'email and password'}. Member since ${when(user.created_at)}.`} />
            <Field label="Name" value={name} onChange={(e) => setName(e.target.value)} error={nameErr} autoComplete="name" />
            <Button type="submit" loading={saving} disabled={name.trim() === (user.name || '')}>Save changes</Button>
          </form>
        </section>
        <section aria-labelledby="u">
          <h2 id="u" className="display text-2xl">Plan and usage</h2>
          <p className="mt-3">Current plan: <strong className="font-semibold capitalize text-gold">{user.plan}</strong></p>
          <div className="mt-4 max-w-md">
            <div className="flex justify-between text-sm"><span>Analyses today</span><span className="font-mono">{u?.analyses_today} / {u?.daily_limit}</span></div>
            <div role="progressbar" aria-label="Daily analyses used" aria-valuemin={0} aria-valuemax={u?.daily_limit} aria-valuenow={u?.analyses_today} className="mt-2 h-2 bg-white/10"><div className={`h-full ${used >= 100 ? 'bg-sev-severe' : 'bg-gold'}`} style={{ width: `${used}%` }} /></div>
            {used >= 100 && <p className="mt-2 text-sm text-sev-severe">You have reached today's limit. It resets daily; upgrade for more.</p>}
          </div>
        </section>
        {/* Paid plans only where billing is set up: an offer nobody can take is noise. */}
        {plans.error ? <ErrorState error={plans.error} onRetry={plans.reload} /> : plans.loading ? <Skeleton className="h-32" /> : plans.data.enabled && <section aria-labelledby="b">
          <h2 id="b" className="display text-2xl">Upgrade</h2>
          {(
            <>
              <div className="mt-4 grid gap-3 sm:grid-cols-2">
                {plans.data.plans.filter((p) => p.price_inr > 0).map((p) => (
                  <div key={p.id} className="border border-hair p-5">
                    <h3 className="display text-2xl">{p.name}</h3>
                    <p className="font-mono text-gold">₹{p.price_inr.toLocaleString()}<span className="text-xs text-faint"> /month</span></p>
                    <p className="mt-1 text-sm text-mute">{p.daily_analyses} analyses per day</p>
                    <Button className="mt-4 w-full" variant="ghost" disabled={!plans.data.enabled || user.plan === p.id} loading={paying === p.id} onClick={() => upgrade(p.id)}>
                      {!plans.data.enabled ? 'Billing not configured' : user.plan === p.id ? 'Current plan' : `Upgrade to ${p.name}`}
                    </Button>
                  </div>
                ))}
              </div>
            </>
          )}
        </section>}
        <Security user={user} />
        <YourData user={user} />
      </div>
    </div>
  )
}
