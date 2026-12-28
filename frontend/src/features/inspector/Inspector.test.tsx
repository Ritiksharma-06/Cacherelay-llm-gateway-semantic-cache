import { QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { expect, it, vi } from 'vitest'
import { createQueryClient } from '../../app/query'
import { SessionProvider } from '../../app/session'
import { elapsedDelta } from '../playground/requestMetrics'
import { Inspector } from './Inspector'

it('computes signed elapsed differences and preserves unavailable measurements', () => {
  expect(elapsedDelta(12.25, 4)).toBe('-8.3 ms')
  expect(elapsedDelta(0, 5)).toBe('+5.0 ms')
  expect(elapsedDelta(3, 3)).toBe('0.0 ms')
  expect(elapsedDelta(undefined, 3)).toBe('Unavailable')
})

it('discards accounting after authorization fails and restores it only after a successful read', async () => {
  const snapshot = () =>
    Response.json({
      start: '2026-12-26T10:00:00Z',
      end: '2026-12-26T11:00:00Z',
      request_count: 1,
      next_cursor: null,
      requests: [
        {
          request_id: 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa',
          created_at: '2026-12-26T10:15:00Z',
          route: 'chat',
          route_alias: 'fake-chat',
          provider: 'fake',
          model: 'fake-v1',
          cache_outcome: 'MISS',
          status: 200,
          latency_ms: 12,
          attempts: [],
        },
      ],
    })
  const fetch = vi
    .fn()
    .mockImplementationOnce(async () =>
      Response.json({ object: 'list', data: [{ object: 'model', id: 'fake-chat' }] }),
    )
    .mockImplementationOnce(async () => snapshot())
    .mockImplementationOnce(async () => Response.json({}, { status: 403 }))
    .mockRejectedValueOnce(new TypeError('Network failure'))
    .mockImplementationOnce(async () => snapshot())
  vi.stubGlobal('fetch', fetch)
  render(
    <QueryClientProvider client={createQueryClient()}>
      <MemoryRouter>
        <SessionProvider>
          <Inspector />
        </SessionProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  )
  fireEvent.change(screen.getByLabelText('Gateway API key'), { target: { value: 'test-key' } })
  fireEvent.click(screen.getByRole('button', { name: 'Connect' }))
  await screen.findByRole('heading', { name: 'Request records' })
  const refresh = () =>
    fireEvent.click(screen.getByRole('button', { name: 'Refresh server accounting' }))
  const row = 'fake-chat · 200 · MISS'
  refresh()
  expect(await screen.findByText(row)).toBeVisible()
  refresh()
  expect(await screen.findByRole('alert')).toHaveTextContent('requires a valid tenant admin key')
  expect(screen.queryByText(row)).toBeNull()
  refresh()
  await waitFor(() =>
    expect(screen.getByRole('button', { name: 'Refresh server accounting' })).toBeEnabled(),
  )
  expect(screen.queryByText(row)).toBeNull()
  refresh()
  expect(await screen.findByText(row)).toBeVisible()
  expect(screen.queryByRole('alert')).toBeNull()
})
