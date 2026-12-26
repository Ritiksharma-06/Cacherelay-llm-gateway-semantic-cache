import { expect, it, vi } from 'vitest'
import { health } from './health'

const checks = { redis: 'up', postgres: 'up' }
const signal = new AbortController().signal

it.each([
  [200, { status: 'ready' }],
  [200, { status: 'ready', checks: { ...checks, redis: 'down' } }],
  [503, { status: 'not_ready', checks }],
  [503, { status: 'not_ready', checks: { ...checks, postgres: false } }],
  [200, { status: 'not_ready', checks: { ...checks, redis: 'down' } }],
] as const)('rejects inconsistent readiness %s %j', async (status, body) => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json(body, { status })))
  await expect(health.ready(signal)).rejects.toMatchObject({ reason: 'invalid' })
})

it('does not surface response bodies on HTTP errors', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('private', { status: 500 })))
  await expect(health.live(signal)).rejects.toMatchObject({ reason: 'http', message: 'http' })
})

it('bounds pending requests and propagates caller cancellation', async () => {
  vi.useFakeTimers()
  vi.stubGlobal(
    'fetch',
    (_path: string, options: { signal: AbortSignal }) =>
      new Promise((_, reject) =>
        options.signal.addEventListener('abort', () => reject(options.signal.reason)),
      ),
  )
  const timeout = expect(health.ready(signal)).rejects.toMatchObject({ reason: 'timeout' })
  await vi.advanceTimersByTimeAsync(5000)
  await timeout
  const controller = new AbortController()
  const result = health.live(controller.signal)
  controller.abort()
  await expect(result).rejects.toMatchObject({ name: 'AbortError' })
  expect(vi.getTimerCount()).toBe(0)
})
