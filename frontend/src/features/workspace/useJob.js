import { useEffect, useState } from 'react'
import { analyses } from '../../api/endpoints'

/** Loads an analysis and polls every 2 s while queued/running. */
export function useJob(id) {
  const [s, setS] = useState({ analysis: null, error: null, loading: !!id })
  const [n, setN] = useState(0)
  useEffect(() => {
    if (!id) { setS({ analysis: null, error: null, loading: false }); return }
    let dead = false, timer
    const ctl = new AbortController()
    setS((x) => ({ analysis: x.analysis?.id === id ? x.analysis : null, error: null, loading: true }))
    const poll = async () => {
      try {
        const { analysis } = await analyses.get(id, ctl.signal)
        if (dead) return
        setS({ analysis, error: null, loading: false })
        if (analysis.status === 'queued' || analysis.status === 'running') timer = setTimeout(poll, 2000)
      } catch (error) {
        if (dead || error.name === 'AbortError') return
        setS((x) => ({ ...x, error, loading: false }))
      }
    }
    poll()
    return () => { dead = true; ctl.abort(); clearTimeout(timer) }
  }, [id, n])
  return { ...s, retry: () => setN((x) => x + 1) }
}
