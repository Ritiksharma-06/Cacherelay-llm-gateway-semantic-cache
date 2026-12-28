import { expect, it } from 'vitest'
import { parseUsage, type Entry } from '../../api/usage'
import { summarize, windowData } from './dashboard'
import { display } from './DashboardCharts'

it('distinguishes sparse daily traffic from zero and incomplete windows', () => {
  const daily = windowData({ start, end, entries: [entry()], capped: false }, 86400)
  expect(display(daily.rps, ' req/s')).toBe('<0.001 req/s')
  expect(display(0, ' req/s')).toBe('0 req/s')
  expect(display(null, ' req/s')).toBe('Unavailable')
})

const end = Date.parse('2026-01-01T12:00:00Z')
const start = end - 86_400_000

function entry(partial: Partial<Entry> = {}): Entry {
  return {
    id: 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa',
    time: end - 1000,
    route: 'chat',
    alias: 'fake-chat',
    provider: 'fake',
    model: 'fake-v1',
    status: 200,
    cache: 'BYPASS',
    latency: 1,
    attempts: [],
    ...partial,
  }
}

it('counts eligible successful outcomes separately from bypass, coalescing and errors', () => {
  const s = summarize([
    entry({ cache: 'EXACT_HIT', latency: 2 }),
    entry({ cache: 'SEMANTIC_HIT', latency: 4 }),
    entry({
      cache: 'MISS',
      latency: 8,
      attempts: [
        { kind: 'generation', started: end - 800, input: 6, output: 2 },
        { kind: 'embedding', started: end - 900, input: null, output: 0 },
      ],
    }),
    entry({ cache: 'COALESCED', latency: 10 }),
    entry({ cache: 'MISS', status: 503, latency: 12 }),
    entry({ status: 429, latency: 18 }),
    entry({ latency: 20 }),
    entry({ route: 'usage', latency: 500 }),
  ])
  expect(s).toMatchObject({
    exact: 1,
    semantic: 1,
    misses: 1,
    coalesced: 1,
    hitRate: 2 / 3,
    total: 7,
    success: 5,
    failed: 2,
    rateLimited: 1,
    calls: 1,
    p50: 10,
    p95: 20,
    p99: 20,
    input: null,
    output: 2,
  })
  expect(summarize([])).toMatchObject({
    total: 0,
    hitRate: null,
    p50: null,
    input: null,
    output: null,
  })
})

it('suppresses truncated intervals and divides a complete page by actual window seconds', () => {
  const entries = [entry(), entry({ time: end - 480_000 }), entry({ time: end - 1_800_000 })]
  const page = { start, end, entries, capped: true }
  const complete = windowData(page, 900)
  expect(complete.truncated).toBe(false)
  expect(complete.rps).toBe(2 / 900)
  expect(complete.bins.map(({ summary }) => summary?.total)).toEqual([0, 0, 1, 0, 0, 1])
  const capped = windowData(page, 3600)
  expect(capped.truncated).toBe(true)
  expect(capped.rps).toBeNull()
  expect(capped.bins.map(({ summary }) => summary?.total ?? null)).toEqual([
    null,
    null,
    null,
    null,
    0,
    2,
  ])
})

it('validates usage records before publishing them to the dashboard', () => {
  const record = {
    request_id: entry().id,
    created_at: new Date(end - 1000).toISOString(),
    route: 'chat',
    route_alias: 'fake-chat',
    provider: null,
    model: null,
    status: 200,
    latency_ms: 4,
    cache_outcome: 'EXACT_HIT',
    attempts: [],
  }
  const body = {
    start: new Date(start).toISOString(),
    end: new Date(end).toISOString(),
    next_cursor: null,
    request_count: 1,
    requests: [record],
  }
  expect(parseUsage(200, body)).toMatchObject({
    entries: [{ id: record.request_id, provider: null }],
  })
  for (const bad of [
    { status: '200' },
    { latency_ms: -1 },
    { cache_outcome: 'unknown' },
    {
      attempts: [
        { kind: 'generation', started_at: record.created_at, tokens_in: -1, tokens_out: 0 },
      ],
    },
  ]) {
    expect(() => parseUsage(200, { ...body, requests: [{ ...record, ...bad }] })).toThrow('invalid')
  }
  expect(() => parseUsage(200, { ...body, request_count: 2 })).toThrow('invalid')
})
