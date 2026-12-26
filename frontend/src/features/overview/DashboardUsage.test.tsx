import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClientProvider } from '@tanstack/react-query'
import { afterEach, expect, it, vi } from 'vitest'
import { createQueryClient } from '../../app/query'
import { SessionProvider } from '../../app/session'
import { DashboardUsage } from './DashboardUsage'

const id = 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa'

function payload(recorded = false) {
  return {
    start: '2026-01-01T00:00:00Z',
    end: '2026-01-02T00:00:00Z',
    next_cursor: null,
    request_count: Number(recorded),
    requests: recorded
      ? [
          {
            request_id: id,
            created_at: '2026-01-01T23:59:59Z',
            route: 'chat',
            route_alias: 'fake-chat',
            provider: null,
            model: null,
            status: 200,
            latency_ms: 5,
            cache_outcome: 'EXACT_HIT',
            attempts: [],
          },
        ]
      : [],
  }
}

function mount() {
  const client = createQueryClient()
  return render(
    <QueryClientProvider client={client}>
      <SessionProvider>
        <DashboardUsage />
      </SessionProvider>
    </QueryClientProvider>,
  )
}

function connect(token = 'test-admin') {
  fireEvent.change(screen.getByLabelText('Tenant admin API key'), { target: { value: token } })
  fireEvent.click(screen.getByRole('button', { name: 'Connect' }))
}

afterEach(() => vi.useRealTimers())

it('shows bounded loading and empty states with a same-origin bearer read', async () => {
  let respond: (response: Response) => void = () => {}
  const fetch = vi.fn(
    () =>
      new Promise<Response>((resolve) => {
        respond = resolve
      }),
  )
  vi.stubGlobal('fetch', fetch)
  mount()
  expect(fetch).not.toHaveBeenCalled()
  connect()
  expect(screen.getByText('Loading tenant activity…')).toBeVisible()
  expect(fetch).toHaveBeenCalledWith(
    '/v1/usage?limit=100',
    expect.objectContaining({
      headers: { Accept: 'application/json', Authorization: 'Bearer test-admin' },
      cache: 'no-store',
      credentials: 'omit',
    }),
  )
  respond(Response.json(payload()))
  expect(await screen.findByText('No recorded chat activity to display.')).toBeVisible()
})

it('polls, retains stale data through failure, and recovers without retry bursts', async () => {
  vi.useFakeTimers()
  let response = () => Response.json(payload(true))
  const fetch = vi.fn(async () => response())
  vi.stubGlobal('fetch', fetch)
  mount()
  connect()
  await act(() => vi.advanceTimersByTimeAsync(10))
  expect(screen.getByText(id)).toBeVisible()

  response = () => Response.json({}, { status: 503 })
  await act(() => vi.advanceTimersByTimeAsync(30_050))
  expect(fetch).toHaveBeenCalledTimes(2)
  expect(screen.getByText(/Stale data/)).toBeVisible()
  expect(screen.getByText(id)).toBeVisible()

  response = () => Response.json(payload())
  await act(() => vi.advanceTimersByTimeAsync(30_050))
  expect(fetch).toHaveBeenCalledTimes(3)
  expect(screen.queryByText(/Stale data/)).toBeNull()
  expect(screen.queryByText(id)).toBeNull()
})

it('cancels old reads and isolates the next tenant session', async () => {
  let signal: AbortSignal | undefined
  let finishOld: (response: Response) => void = () => {}
  vi.stubGlobal(
    'fetch',
    vi.fn(async (_path: string, options: RequestInit) => {
      if ((options.headers as Record<string, string>).Authorization === 'Bearer old-key') {
        signal = options.signal ?? undefined
        return new Promise<Response>((resolve) => {
          finishOld = resolve
        })
      }
      return Response.json(payload())
    }),
  )
  mount()
  connect('old-key')
  fireEvent.click(screen.getByRole('button', { name: 'Disconnect key' }))
  expect(signal?.aborted).toBe(true)
  connect('new-key')
  finishOld(Response.json(payload(true)))
  expect(await screen.findByText('No recorded chat activity to display.')).toBeVisible()
  expect(screen.queryByText(id)).toBeNull()
})

it('hides a previously authorized tenant page when its access is revoked', async () => {
  vi.useFakeTimers()
  const fetch = vi
    .fn()
    .mockImplementationOnce(async () => Response.json(payload(true)))
    .mockImplementation(async () => Response.json({}, { status: 403 }))
  vi.stubGlobal('fetch', fetch)
  mount()
  connect()
  await act(() => vi.advanceTimersByTimeAsync(10))
  expect(screen.getByText(id)).toBeVisible()
  await act(() => vi.advanceTimersByTimeAsync(90_050))
  expect(screen.getByRole('alert')).toHaveTextContent('Usage requires a tenant admin key.')
  expect(screen.queryByText(id)).toBeNull()
  expect(fetch).toHaveBeenCalledTimes(2)
})

it('allows the range to change without another network request', async () => {
  const fetch = vi.fn(async () => Response.json(payload(true)))
  vi.stubGlobal('fetch', fetch)
  mount()
  connect()
  await screen.findByText(id)
  fireEvent.change(screen.getByRole('combobox', { name: 'Time range' }), {
    target: { value: '3600' },
  })
  await waitFor(() => expect(screen.getByRole('combobox')).toHaveValue('3600'))
  expect(fetch).toHaveBeenCalledTimes(1)
})
