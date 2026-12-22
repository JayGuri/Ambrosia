export const fmt = (n, d = 1) => (n == null || Number.isNaN(n) ? '–' : Number(n).toLocaleString(undefined, { maximumFractionDigits: d }))
export const pct = (p, d = 0) => (p == null ? '–' : `${(p * 100).toFixed(d)}%`)
// Browsers disagree on September in en-GB ('Sept' or 'Sep'); the briefings write 'Sep'.
const sep = (s) => s.replace('Sept', 'Sep')
export const when = (iso) => (iso ? sep(new Date(iso).toLocaleString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' })).replace(',', ' ·') : '–') // "22 Dec 2026 · 13:17"
/** The one date format, matching the briefings: 'Sat 26 Dec 2026'. */
export const day = (iso) => sep(new Date(iso + (iso.length === 10 ? 'T00:00:00' : '')).toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' })).replace(',', '')
/** 1st, 2nd, 3rd, 11th, 91st */
export const ordinal = (n) => { const x = Math.round(n), t = x % 100; return `${x}${(t > 10 && t < 14 ? 0 : { 1: 'st', 2: 'nd', 3: 'rd' }[x % 10]) || 'th'}` }
/** Forecast score as a 0-100 signal. Never a percentage: that reads as a chance of flooding. */
export const signal = (p) => (p == null ? '–' : `${Math.round(p * 100)}/100`)
export const ymd = (d) => { const x = new Date(d); return `${x.getFullYear()}-${String(x.getMonth() + 1).padStart(2, '0')}-${String(x.getDate()).padStart(2, '0')}` }
export const addDays = (d, n) => { const x = new Date(d); x.setDate(x.getDate() + n); return x }
export const KIND_LABEL = { detection: 'Flood detection', forecast: 'Flood forecast', risk: 'District risk', lifeline: 'Lifeline access' }
export const STATUS_LABEL = { queued: 'Queued', running: 'Running', succeeded: 'Succeeded', failed: 'Failed', cancelled: 'Cancelled' }

// Set VITE_CONTACT_EMAIL at build time to publish a contact address (footer, sign-in help, privacy requests).
export const CONTACT_EMAIL = import.meta.env.VITE_CONTACT_EMAIL || ''
