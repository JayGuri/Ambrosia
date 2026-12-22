import { forwardRef, useId } from 'react'
import { Link } from 'react-router-dom'
import { LEVELS, LEVEL_LABEL, levelIndex } from '../lib/severity'
import { useToasts } from '../app/toast'

const cx = (...a) => a.filter(Boolean).join(' ')

const BTN = {
  primary: 'bg-gold text-ink hover:bg-gold/90 font-semibold',
  ghost: 'border border-hair text-ivory/90 hover:bg-white/5',
  danger: 'border border-sev-severe/50 text-sev-severe hover:bg-sev-severe/10',
  quiet: 'text-mute hover:text-ivory',
}
export function Button({ variant = 'primary', loading, className, children, as: As = 'button', ...p }) {
  return (
    <As
      {...p}
      disabled={p.disabled || loading}
      aria-busy={loading || undefined}
      className={cx('inline-flex min-h-[44px] items-center justify-center gap-2 rounded-sm px-5 text-sm transition-[background,transform] duration-150 active:scale-[0.98] disabled:cursor-not-allowed disabled:opacity-50', BTN[variant], className)}
    >
      {loading && <Spinner />}
      {children}
    </As>
  )
}
export const LinkButton = (p) => <Button as={Link} {...p} />

export function Spinner({ className }) {
  return <span aria-hidden className={cx('inline-block h-4 w-4 animate-spin rounded-full border-2 border-current border-t-transparent', className)} />
}

export const Field = forwardRef(function Field({ label, error, hint, className, ...p }, ref) {
  const id = useId()
  const desc = error ? `${id}-e` : hint ? `${id}-h` : undefined
  return (
    <div className={className}>
      <label htmlFor={id} className="mb-1.5 block text-sm text-ivory/80">{label}</label>
      <input
        ref={ref} id={id} aria-invalid={!!error || undefined} aria-describedby={desc}
        {...p}
        className={cx('min-h-[44px] w-full rounded-sm border bg-ink-3 px-3 text-sm text-ivory placeholder:text-faint', error ? 'border-sev-severe' : 'border-hair hover:border-white/20')}
      />
      {error ? <p id={desc} className="mt-1.5 flex items-start gap-1.5 text-xs text-sev-severe"><span aria-hidden>!</span>{error}</p>
        : hint ? <p id={desc} className="mt-1.5 text-xs text-faint">{hint}</p> : null}
    </div>
  )
})

export function Select({ label, children, className, ...p }) {
  const id = useId()
  return (
    <div className={className}>
      <label htmlFor={id} className="mb-1.5 block text-sm text-ivory/80">{label}</label>
      <select id={id} {...p} className="min-h-[44px] w-full rounded-sm border border-hair bg-ink-3 px-2 text-sm text-ivory">{children}</select>
    </div>
  )
}

export const Skeleton = ({ className }) => <div aria-hidden className={cx('skeleton', className)} />

export function ErrorState({ error, onRetry, title = 'Could not load this', action }) {
  return (
    <div role="alert" className="rounded-sm border border-sev-severe/30 bg-sev-severe/5 p-5">
      <p className="font-medium text-ivory">{title}</p>
      <p className="mt-1 text-sm text-mute">{error?.message || 'Something went wrong.'}</p>
      {onRetry && <Button variant="ghost" className="mt-4" onClick={onRetry}>Try again</Button>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  )
}
/** An analysis that does not exist (or is someone else's) will not appear on retry: say so and point to the archive. */
export function AnalysisError({ error, onRetry, title }) {
  if (error?.status === 404 || error?.status === 403) return (
    <ErrorState title="Analysis not found" error={{ message: 'This analysis does not exist, or it belongs to another account.' }}
      action={<LinkButton variant="ghost" to="/app/archive">Open your archive</LinkButton>} />
  )
  return <ErrorState error={error} onRetry={onRetry} title={title} />
}
/** Arrow keys, Home and End move between tabs in a role="tablist" (WAI-ARIA tabs pattern, automatic activation). */
export function onTabKeys(e) {
  const tabs = [...e.currentTarget.querySelectorAll('[role="tab"]')]
  const i = tabs.indexOf(document.activeElement)
  if (i < 0) return
  const j = { ArrowRight: i + 1, ArrowDown: i + 1, ArrowLeft: i - 1, ArrowUp: i - 1, Home: 0, End: tabs.length - 1 }[e.key]
  if (j === undefined) return
  e.preventDefault()
  const t = tabs[(j + tabs.length) % tabs.length]
  t.focus(); t.click()
}
export function EmptyState({ title, children, action }) {
  return (
    <div className="rounded-sm border border-dashed border-white/15 p-8 text-center">
      <p className="display text-2xl">{title}</p>
      {children && <p className="mx-auto mt-2 max-w-sm text-sm text-mute">{children}</p>}
      {action && <div className="mt-5">{action}</div>}
    </div>
  )
}

/** Severity is conveyed by a label AND a 4-bar signal glyph, never colour alone. */
export function LevelBadge({ level, className }) {
  if (!level) return <span className="label">No level</span>
  if (level === 'scenario') return (
    <span title="A what-if run on a drawn circle, not an observed flood" className={cx('inline-flex items-center rounded-sm border border-dashed px-2 py-0.5 text-xs font-medium', className)}
      style={{ color: 'rgb(var(--sev-scenario))', borderColor: 'rgb(var(--sev-scenario) / .6)' }}>Scenario</span>
  )
  const n = levelIndex(level)
  return (
    <span className={cx('inline-flex items-center gap-2 rounded-sm border px-2 py-0.5 text-xs font-medium', className)}
      style={{ color: `rgb(var(--sev-${level}))`, borderColor: `rgb(var(--sev-${level}) / .45)`, background: `rgb(var(--sev-${level}) / .08)` }}>
      <svg width="14" height="12" viewBox="0 0 14 12" aria-hidden>
        {[0, 1, 2, 3].map((i) => (
          <rect key={i} x={i * 3.6} y={9 - i * 3} width="2.4" height={3 + i * 3} fill="currentColor" opacity={i < n ? 1 : 0.22} />
        ))}
      </svg>
      {LEVEL_LABEL[level]}
    </span>
  )
}
export const LevelScale = () => (
  <div className="flex flex-wrap gap-1.5">{LEVELS.map((l) => <LevelBadge key={l} level={l} />)}</div>
)

export function Toaster() {
  const { items, dismiss } = useToasts()
  return (
    <div className="pointer-events-none fixed bottom-4 right-4 z-[90] flex max-w-sm flex-col gap-2" role="status" aria-live="polite">
      {items.map((t) => (
        <div key={t.id} className={cx('pointer-events-auto flex items-start gap-3 rounded-sm border bg-ink-2 px-4 py-3 text-sm shadow-xl', t.tone === 'error' ? 'border-sev-severe/50' : t.tone === 'success' ? 'border-sev-low/50' : 'border-hair')}>
          <span className="flex-1">{t.message}</span>
          <button aria-label="Dismiss" onClick={() => dismiss(t.id)} className="text-mute hover:text-ivory">×</button>
        </div>
      ))}
    </div>
  )
}

export const Logo = ({ className, compact }) => (
  <Link to="/" className={cx('inline-flex items-center gap-2.5', className)} aria-label="Ambrosia home">
    <img src="/logo.png" alt="" width="26" height="26" className="h-[26px] w-[26px] object-contain" />
    <span className={cx('display text-xl tracking-[0.3em]', compact && 'hidden sm:inline')}>AMBROSIA</span>
  </Link>
)

export function Stat({ label, value, unit }) {
  return (
    <div className="border-l border-hair pl-3">
      <div className="label">{label}</div>
      <div className="mt-0.5 font-mono text-lg text-ivory">{value}{unit && <span className="ml-1 text-xs text-faint">{unit}</span>}</div>
    </div>
  )
}
