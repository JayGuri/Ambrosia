import { afterEach, describe, expect, it, vi } from 'vitest'
import { api, ApiError, onUnauthorized } from './client'
import { analyses } from './endpoints'

const res = (status, body, text) => ({ ok: status < 400, status, json: () => (text ? Promise.reject(new SyntaxError('Unexpected token <')) : Promise.resolve(body)) })
afterEach(() => vi.unstubAllGlobals())

describe('api client', () => {
  it('maps the contract error shape, including field errors', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(res(422, { error: { code: 'validation_error', message: 'Bad.', details: { fields: { email: 'Invalid' } } } })))
    const e = await api('/x').catch((x) => x)
    expect(e).toBeInstanceOf(ApiError)
    expect(e).toMatchObject({ status: 422, code: 'validation_error', message: 'Bad.', fields: { email: 'Invalid' } })
  })
  it('never leaks raw parse errors from HTML responses', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(res(502, null, true)))
    const e = await api('/x').catch((x) => x)
    expect(e.message).not.toMatch(/Unexpected token/)
    expect(e.status).toBe(502)
  })
  it('maps network failure to a friendly error', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')))
    const e = await api('/x').catch((x) => x)
    expect(e).toMatchObject({ code: 'network_error', status: 0 })
  })
  it('sends credentials and calls the 401 handler', async () => {
    const f = vi.fn().mockResolvedValue(res(401, { error: { code: 'unauthorized', message: 'No.' } }))
    vi.stubGlobal('fetch', f)
    const h = vi.fn(); onUnauthorized(h)
    await api('/analyses').catch(() => {})
    expect(f.mock.calls[0][1].credentials).toBe('include')
    expect(h).toHaveBeenCalled()
  })
  it('rejects non-UUID analysis ids before any request', async () => {
    const f = vi.fn(); vi.stubGlobal('fetch', f)
    await expect(analyses.get('../auth/me')).rejects.toMatchObject({ status: 404 })
    expect(() => analyses.fileUrl('0f8fad5b-d9cb-469f-a165-70867728950e', '../x')).toThrow()
    expect(f).not.toHaveBeenCalled()
  })
})
