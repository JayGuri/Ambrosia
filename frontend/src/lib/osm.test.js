import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { osm } from '../api/endpoints'
import { complete, sendMap } from './osm'

vi.mock('../api/endpoints', () => ({ osm: { queries: vi.fn(), upload: vi.fn() } }))
const bytes = (s) => new TextEncoder().encode(s).buffer
const reply = (text, ok = true) => ({ ok, arrayBuffer: async () => bytes(text) })
const GOOD = '{"elements": []}'
beforeEach(() => { vi.clearAllMocks(); osm.queries.mockResolvedValue({ queries: [{ key: 'k1', query: 'roads' }, { key: 'k2', query: 'places' }] }) })
afterEach(() => vi.unstubAllGlobals())

it('tells a complete reply from an error page and a partial one', () => {
  expect(complete(bytes(`\n${GOOD}\n`))).toBe(true)
  expect(complete(bytes('<html>busy</html>'))).toBe(false)
  expect(complete(bytes('{"elements": [], "remark": "runtime error: Query timed out"}'))).toBe(false)
  expect(complete(bytes('{"elements": ['))).toBe(false)
})
it('hands over every reply, trying the second server when the first is busy', async () => {
  const f = vi.fn(async (url, { body }) => (url.includes('overpass-api.de') && body.get('data') === 'roads' ? reply('busy', false) : reply(GOOD)))
  vi.stubGlobal('fetch', f)
  await sendMap('lifeline', {})
  expect(osm.upload.mock.calls.map((c) => c[0]).sort()).toEqual(['k1', 'k2'])
  expect(f).toHaveBeenCalledTimes(3)
})
it('never stands in the way: other kinds are skipped and failures are left to the server', async () => {
  vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('blocked')))
  await sendMap('forecast', {})
  expect(osm.queries).not.toHaveBeenCalled()
  await sendMap('risk', {})
  expect(osm.upload).not.toHaveBeenCalled()
  osm.queries.mockRejectedValue(new Error('422'))
  await sendMap('risk', {})
})
it('waits and asks again when it was only asked too often', async () => {
  vi.useFakeTimers()
  let asked = 0
  vi.stubGlobal('fetch', vi.fn(async () => (++asked <= 2 ? { ok: false, status: 429 } : reply(GOOD))))
  osm.queries.mockResolvedValue({ queries: [{ key: 'k1', query: 'roads' }] })
  const done = sendMap('lifeline', {})
  await vi.advanceTimersByTimeAsync(6000)
  vi.useRealTimers()
  await done
  expect(asked).toBe(3)
  expect(osm.upload).toHaveBeenCalledTimes(1)
})
