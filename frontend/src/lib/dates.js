import { addDays, ymd } from './format'

/** Presets are relative to today; post.end is capped at today (API rule). */
export const DATE_PRESETS = [
  { id: '30', label: 'Last 30 days vs. 30 days before', len: 30 },
  { id: '14', label: 'Last 14 days vs. 14 days before', len: 14 },
  { id: '45', label: 'Last 45 days vs. 45 days before', len: 45 },
]
export function presetWindows(len, today = new Date()) {
  const postEnd = today
  const postStart = addDays(postEnd, -(len - 1))
  const preEnd = addDays(postStart, -1)
  const preStart = addDays(preEnd, -(len - 1))
  return { pre: { start: ymd(preStart), end: ymd(preEnd) }, post: { start: ymd(postStart), end: ymd(postEnd) } }
}
const span = (w) => Math.round((new Date(w.end) - new Date(w.start)) / 864e5) + 1

/** Mirrors the API rules: windows 6-60 days, pre.end < post.start, post.end <= today. */
export function validateWindows({ pre, post }, today = new Date()) {
  const e = {}
  for (const [k, w] of [['pre', pre], ['post', post]]) {
    if (!w.start || !w.end) e[k] = 'Choose a start and end date.'
    else if (w.end < w.start) e[k] = 'End must be after start.'
    else if (span(w) < 6 || span(w) > 60) e[k] = 'Each period must be 6 to 60 days.'
    else if (w.start < '2015-01-01') e[k] = 'Sentinel-1 radar data starts in 2015. Choose later dates.'
  }
  if (!e.pre && !e.post && pre.end >= post.start) e.post = 'The period to check must start after the reference period ends.'
  if (!e.post && post.end > ymd(today)) e.post = 'The period to check cannot end in the future.'
  return e
}
