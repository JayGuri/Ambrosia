import { useCallback, useEffect, useRef, useState } from 'react'

/** Minimal loading/error/data hook with retry; ignores results from stale runs. */
export function useQuery(fn, deps = []) {
  const [s, setS] = useState({ data: null, error: null, loading: true })
  const run = useRef(0)
  const fnRef = useRef(fn)
  fnRef.current = fn
  const load = useCallback(() => {
    const id = ++run.current
    setS((x) => ({ ...x, loading: true, error: null }))
    fnRef.current().then(
      (data) => id === run.current && setS({ data, error: null, loading: false }),
      (error) => id === run.current && setS({ data: null, error, loading: false }),
    )
  }, [])
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { load(); return () => { run.current++ } }, deps)
  return { ...s, reload: load, setData: (data) => setS((x) => ({ ...x, data })) }
}
