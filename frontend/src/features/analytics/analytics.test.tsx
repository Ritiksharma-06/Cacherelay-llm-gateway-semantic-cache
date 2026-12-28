import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClientProvider } from '@tanstack/react-query'
import { expect, it, vi } from 'vitest'
import { parseUsage } from '../../api/usage'
import { createQueryClient } from '../../app/query'
import { SessionProvider } from '../../app/session'
import { windowData } from '../overview/dashboard'
import { CacheAnalytics } from './Analytics'
import { chatAttempts, groupAttempts, knownSubtotal, summarizeAttempts, usd } from './metrics'

const stamp = '2026-12-26T01:00:00Z'
const attempt = {
  kind: 'generation',
  started_at: stamp,
  provider: 'fake',
  model: 'synthetic',
  status: 'success',
  latency_ms: 10,
  tokens_in: 3,
  tokens_out: 2,
  retry: false,
  fallback: false,
  estimated_usd: '5E-12',
  price_version: 'v1',
}
const body = {
  start: '2026-12-26T00:00:00Z',
  end: '2026-12-26T01:01:00Z',
  next_cursor: null,
  request_count: 4,
  requests: ['MISS', 'EXACT_HIT', 'COALESCED', 'BYPASS'].map((cache_outcome, i) => ({
    request_id: '00000000-0000-0000-0000-00000000000' + i,
    created_at: stamp,
    route: 'chat',
    route_alias: 'fake-chat',
    provider: 'fake',
    model: 'synthetic',
    status: 200,
    latency_ms: 10,
    cache_outcome,
    attempts: i === 0 ? [attempt] : [],
  })),
}

it('separates reuse types and sums priced generation attempts with fixed decimal precision', () => {
  const usage = parseUsage(200, body)
  const summary = windowData(usage, 900).summary
  expect(summary).toMatchObject({ hitRate: 0.5, exact: 1, coalesced: 1, bypass: 1, calls: 1 })
  const attempts = chatAttempts(usage.entries)
  expect(JSON.parse(JSON.stringify(attempts))[0].estimatedUsd).toBe('5E-12')
  expect(groupAttempts(attempts, 'provider')).toEqual([['fake', attempts]])
  const observed = summarizeAttempts(attempts)
  expect(observed).toMatchObject({
    count: 1,
    input: 3,
    output: 2,
    known: 5n,
    unknown: 0,
    failures: 0,
    lastSuccess: Date.parse(stamp),
    p95: 10,
  })
  expect(usd(observed.known)).toBe('$0.000000000005')
  expect(knownSubtotal(summarizeAttempts([{ ...attempts[0]!, estimatedUsd: '0E-12' }]))).toBe(
    '$0.00',
  )
  const degraded = summarizeAttempts([
    {
      ...attempts[0]!,
      input: null,
      estimatedUsd: null,
      status: 'timeout',
      retry: true,
      fallback: true,
    },
  ])
  expect(degraded).toMatchObject({
    input: null,
    output: 2,
    unknown: 1,
    failures: 1,
    retries: 1,
    fallback: 1,
    lastSuccess: null,
  })
  expect(knownSubtotal(degraded)).toBe('Unavailable')
  expect(() =>
    parseUsage(200, {
      ...body,
      requests: body.requests.map((row, index) =>
        index === 0 ? { ...row, attempts: [{ ...attempt, estimated_usd: 'NaN' }] } : row,
      ),
    }),
  ).toThrow('invalid')
})

it('keeps capped intervals incomplete even if the oldest record belongs to another alias', () => {
  const page = parseUsage(200, body)
  const last = { ...page.entries[0]!, alias: 'other', time: page.end - 700_000 }
  const view = windowData(
    { ...page, capped: true, entries: [...page.entries, last] },
    900,
    'fake-chat',
  )
  expect(view.summary.total).toBe(4)
  expect(view.truncated).toBe(true)
  expect(view.bins.map((bin) => bin.summary === null)).toEqual([
    true,
    true,
    false,
    false,
    false,
    false,
  ])
})

it('retains stale readings during an outage and removes them on authorization denial', async () => {
  let status = 200
  const requests = vi.fn(async () => Response.json(body, { status }))
  vi.stubGlobal('fetch', requests)
  render(
    <QueryClientProvider client={createQueryClient()}>
      <SessionProvider>
        <CacheAnalytics />
      </SessionProvider>
    </QueryClientProvider>,
  )
  const user = userEvent.setup()
  await user.type(screen.getByLabelText('Tenant admin API key'), 'demo-key')
  await user.click(screen.getByRole('button', { name: 'Connect' }))
  expect(await screen.findByText('50%')).toBeVisible()
  const alias = screen.getByLabelText('Request alias')
  await user.selectOptions(alias, 'fake-chat')
  const refresh = screen.getByRole('button', { name: 'Refresh accounting' })
  status = 503
  await user.click(refresh)
  expect(await screen.findByText(/Stale data/)).toBeVisible()
  expect(screen.getByText('50%')).toBeVisible()
  status = 403
  await user.click(refresh)
  expect(
    await screen.findByText(/disconnect and connect with a key that has admin access/i),
  ).toBeVisible()
  expect(screen.queryByText('50%')).toBeNull()
  expect(alias).toHaveValue('')
  expect(screen.queryByRole('option', { name: 'fake-chat' })).toBeNull()
  status = 503
  await user.click(refresh)
  expect(await screen.findByText(/accounting unavailable/)).toBeVisible()
  expect(screen.queryByText('50%')).toBeNull()
  status = 200
  await user.click(refresh)
  expect(await screen.findByText('50%')).toBeVisible()
  await user.click(screen.getByRole('button', { name: 'Disconnect key' }))
  expect(screen.queryByText('50%')).toBeNull()
  expect(requests).toHaveBeenCalledTimes(5)
})
