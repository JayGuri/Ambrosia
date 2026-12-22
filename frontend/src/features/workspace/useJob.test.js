import { afterEach, describe, expect, it, vi } from 'vitest'
import { act, renderHook } from '@testing-library/react'
import { backoff, transient, useJob } from './useJob'
import { analyses } from '../../api/endpoints'
import { ApiError } from '../../api/client'

const ID = '0b2f5c1e-1111-4222-8333-944455556666'
const job = (status, progress = 0.5) => ({ analysis: { id: ID, kind: 'detection', status, progress, stage: 'Working' } })
const offline = new ApiError({ status: 0, code: 'network_error', message: 'Cannot reach the server.' })

afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks() })

describe('useJob', () => {
  it('keeps polling through a dropped connection and recovers without a reload', async () => {
    vi.useFakeTimers()
    const get = vi.spyOn(analyses, 'get')
      .mockResolvedValueOnce(job('running', 0.2))
      .mockRejectedValueOnce(offline)
      .mockRejectedValueOnce(offline)
      .mockResolvedValueOnce(job('succeeded', 1))
    const { result } = renderHook(() => useJob(ID))
    await act(() => vi.advanceTimersByTimeAsync(0))
    expect(result.current.analysis.progress).toBe(0.2)
    await act(() => vi.advanceTimersByTimeAsync(2000)) // first failure
    expect(result.current.reconnecting).toBe(true)
    expect(result.current.analysis.progress).toBe(0.2) // last good state stays on screen
    await act(() => vi.advanceTimersByTimeAsync(2000)) // second failure after 2 s backoff
    await act(() => vi.advanceTimersByTimeAsync(4000)) // then 4 s, and the server answers
    expect(result.current.reconnecting).toBe(false)
    expect(result.current.analysis.status).toBe('succeeded')
    expect(get).toHaveBeenCalledTimes(4)
    await act(() => vi.advanceTimersByTimeAsync(30000))
    expect(get).toHaveBeenCalledTimes(4) // finished: no more polling
  })

  it('stops on errors that will not fix themselves', async () => {
    vi.useFakeTimers()
    const get = vi.spyOn(analyses, 'get').mockRejectedValue(new ApiError({ status: 404, code: 'not_found', message: 'Not found.' }))
    const { result } = renderHook(() => useJob(ID))
    await act(() => vi.advanceTimersByTimeAsync(60000))
    expect(get).toHaveBeenCalledTimes(1)
    expect(result.current.error.status).toBe(404)
    expect(result.current.reconnecting).toBe(false)
  })

  it('classifies errors and backs off to 15 s', () => {
    expect([0, 429, 502, 503].every((status) => transient({ status }))).toBe(true)
    expect([400, 401, 403, 404, 422].some((status) => transient({ status }))).toBe(false)
    expect([0, 1, 2, 3, 9].map(backoff)).toEqual([2000, 4000, 8000, 15000, 15000])
  })
})
