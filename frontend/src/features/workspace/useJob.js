import { useEffect, useRef, useState } from 'react'
import { analyses } from '../../api/endpoints'
import { toast } from '../../app/toast'

const live = (a) => a?.status === 'queued' || a?.status === 'running'
/** Errors worth waiting out: no connection, a restarting or overloaded server. A 404 or 403 will not fix itself. */
export const transient = (e) => e?.status === 0 || e?.status === 429 || e?.status >= 500
/** 2 s, 4 s, 8 s, then every 15 s. */
export const backoff = (failures) => Math.min(15000, 2000 * 2 ** failures)

/**
 * Loads an analysis and polls every 2 s while it is queued or running. A dropped connection or a restarting server
 * never freezes it: polling keeps retrying with backoff, resumes at once when the tab is visible or back online, and
 * reports `reconnecting` with the time of the last good update.
 */
export function useJob(id) {
  const [s, setS] = useState({ analysis: null, error: null, loading: !!id, reconnecting: false, lastOk: null })
  const [n, setN] = useState(0)
  const pollNow = useRef(() => {})
  useEffect(() => {
    if (!id) { setS({ analysis: null, error: null, loading: false, reconnecting: false, lastOk: null }); return }
    let dead = false, timer, failures = 0, pending = true, inFlight = false
    const ctl = new AbortController()
    setS((x) => ({ ...x, analysis: x.analysis?.id === id ? x.analysis : null, error: null, loading: true, reconnecting: false }))
    const schedule = (ms) => { clearTimeout(timer); timer = setTimeout(poll, ms) }
    const poll = async () => {
      if (dead || inFlight) return
      inFlight = true
      clearTimeout(timer)
      try {
        const { analysis } = await analyses.get(id, ctl.signal)
        if (dead) return
        failures = 0
        pending = live(analysis)
        setS({ analysis, error: null, loading: false, reconnecting: false, lastOk: Date.now() })
        if (pending) schedule(2000)
      } catch (error) {
        if (dead || error.name === 'AbortError') return
        if (transient(error)) {
          pending = true
          setS((x) => ({ ...x, loading: false, reconnecting: true, error: x.analysis ? null : error }))
          schedule(backoff(failures++))
        } else {
          pending = false
          setS((x) => ({ ...x, error, loading: false, reconnecting: false }))
        }
      } finally {
        inFlight = false
      }
    }
    const wake = () => { if (pending && document.visibilityState !== 'hidden') poll() }
    pollNow.current = poll
    window.addEventListener('online', wake)
    document.addEventListener('visibilitychange', wake)
    poll()
    return () => {
      dead = true; ctl.abort(); clearTimeout(timer)
      window.removeEventListener('online', wake)
      document.removeEventListener('visibilitychange', wake)
    }
  }, [id, n])

  const cancel = async () => {
    try {
      const { analysis } = await analyses.cancel(id)
      setS((x) => ({ ...x, analysis }))
    } catch (e) {
      if (e?.status === 409) pollNow.current() // it finished first: show the real outcome
      else toast(e?.message || 'Could not cancel. Try again.', 'error')
    }
  }
  return { ...s, retry: () => setN((x) => x + 1), cancel }
}
