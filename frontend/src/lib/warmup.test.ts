import { afterEach, describe, expect, it, vi } from 'vitest'
import { API_URL } from '../env'
import { AUTH_TIMEOUT_MS, WARMUP_TIMEOUT_MS, warmUpApi } from './api'
import { UPSTREAM_TIMEOUT_MS } from '../../edge/apiProxy'

describe('warmUpApi — MPL-012', () => {
  afterEach(() => {
    vi.useRealTimers()
    vi.restoreAllMocks()
  })

  it('deduplicates overlapping warmups and clears the timer on completion', async () => {
    vi.useFakeTimers()
    let finish!: (response: Response) => void
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation(
      () => new Promise<Response>((resolve) => { finish = resolve }),
    )
    const first = warmUpApi()
    const second = warmUpApi()
    expect(first).toBe(second)
    await Promise.resolve()
    expect(fetchMock).toHaveBeenCalledTimes(1)
    expect(fetchMock).toHaveBeenCalledWith(`${API_URL}/health`, {
      method: 'GET', cache: 'no-store', credentials: 'omit', signal: expect.any(AbortSignal),
    })
    finish(new Response(null, { status: 200 }))
    await first
    expect(vi.getTimerCount()).toBe(0)
  })

  it('aborts a hanging warmup and permits a later human-triggered attempt', async () => {
    vi.useFakeTimers()
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation(
      (_url, init) => new Promise<Response>((_resolve, reject) => {
        init?.signal?.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')))
      }),
    )
    const first = warmUpApi()
    await Promise.resolve()
    const signal = fetchMock.mock.calls[0][1]?.signal
    await vi.advanceTimersByTimeAsync(WARMUP_TIMEOUT_MS - 1)
    expect(signal?.aborted).toBe(false)
    await vi.advanceTimersByTimeAsync(1)
    await first
    expect(signal?.aborted).toBe(true)
    expect(fetchMock).toHaveBeenCalledTimes(1)
    expect(vi.getTimerCount()).toBe(0)
    fetchMock.mockResolvedValue(new Response(null, { status: 200 }))
    await warmUpApi()
    expect(fetchMock).toHaveBeenCalledTimes(2)
    expect(vi.getTimerCount()).toBe(0)
  })

  it('ignores network failure without retries or leftover timers', async () => {
    vi.useFakeTimers()
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockRejectedValue(new TypeError('offline'))
    await expect(warmUpApi()).resolves.toBeUndefined()
    expect(fetchMock).toHaveBeenCalledTimes(1)
    expect(vi.getTimerCount()).toBe(0)
  })

  it('preserves the cold-start budget and lets the proxy expire first', () => {
    expect(AUTH_TIMEOUT_MS).toBe(60_000)
    expect(WARMUP_TIMEOUT_MS).toBe(AUTH_TIMEOUT_MS)
    expect(UPSTREAM_TIMEOUT_MS).toBeLessThan(WARMUP_TIMEOUT_MS)
  })
})
