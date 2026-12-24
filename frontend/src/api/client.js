export class ApiError extends Error {
  constructor({ status = 0, code = 'unknown', message = 'Something went wrong.', fields = null }) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.fields = fields
  }
}

let unauthorizedHandler = null
/** The session store registers itself here so a 401 clears it and redirects. */
export const onUnauthorized = (fn) => { unauthorizedHandler = fn }

const FALLBACK = {
  401: 'Your session has ended. Please sign in again.',
  403: 'You do not have access to this.',
  404: 'We could not find that.',
  429: 'Too many requests. Try again shortly.',
  500: 'The server hit an unexpected problem. Try again.',
  502: 'A data provider is unavailable. Try again shortly.',
  503: 'The service is temporarily unavailable.',
}

/** Turn any failed Response (or network failure) into an ApiError. Never leaks parse errors. */
export async function toApiError(res) {
  let body = null
  try { body = await res.json() } catch { /* non-JSON body (HTML error page, empty) */ }
  const err = body && typeof body === 'object' ? body.error : null
  return new ApiError({
    status: res.status,
    code: err?.code || (res.status === 401 ? 'unauthorized' : 'http_error'),
    message: err?.message || FALLBACK[res.status] || `Request failed (${res.status}).`,
    fields: err?.details?.fields || null,
  })
}

export async function api(path, { method = 'GET', body, blob, query, signal, raw = false, skip401 = false } = {}) {
  let url = `/api${path}`
  if (query) {
    const qs = new URLSearchParams(Object.entries(query).filter(([, v]) => v != null && v !== ''))
    if ([...qs].length) url += `?${qs}`
  }
  let res
  try {
    res = await fetch(url, {
      method,
      credentials: 'include',
      signal,
      headers: blob ? { 'Content-Type': 'application/gzip' } : body !== undefined ? { 'Content-Type': 'application/json' } : undefined,
      body: blob || (body !== undefined ? JSON.stringify(body) : undefined),
    })
  } catch (e) {
    if (e?.name === 'AbortError') throw e
    throw new ApiError({ status: 0, code: 'network_error', message: 'Cannot reach the server. Check your connection and retry.' })
  }
  if (!res.ok) {
    const err = await toApiError(res)
    if (res.status === 401 && !skip401 && unauthorizedHandler) unauthorizedHandler()
    throw err
  }
  if (res.status === 204) return null
  if (raw) return res
  try {
    return await res.json()
  } catch {
    throw new ApiError({ status: res.status, code: 'bad_response', message: 'The server sent an unreadable response.' })
  }
}
