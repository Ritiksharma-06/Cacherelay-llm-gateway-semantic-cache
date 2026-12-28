import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { expect, it, vi } from 'vitest'
import { App } from './App'
import { createQueryClient } from './query'

function mount(path = '/') {
  render(
    <QueryClientProvider client={createQueryClient()}>
      <MemoryRouter initialEntries={[path]}>
        <App />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

it('checks only public health endpoints and displays real dependency failures', async () => {
  const fetch = vi.fn(async (path: string) =>
    path === '/health/live'
      ? Response.json({ status: 'alive' })
      : Response.json(
          { status: 'not_ready', checks: { redis: 'down', postgres: 'up' } },
          { status: 503 },
        ),
  )
  vi.stubGlobal('fetch', fetch)
  mount('/?live=1')
  expect(screen.getByText('Checking gateway')).toBeVisible()
  expect(await screen.findByText('Not ready')).toBeVisible()
  expect(screen.getByText('Redis').parentElement).toHaveTextContent('down')
  expect(screen.getByText('PostgreSQL').parentElement).toHaveTextContent('up')
  expect(screen.getByText('alive')).toBeVisible()
  expect(fetch).toHaveBeenCalledTimes(2)
  for (const endpoint of ['/health/live', '/health/ready']) {
    expect(fetch).toHaveBeenCalledWith(
      endpoint,
      expect.objectContaining({ cache: 'no-store', credentials: 'omit' }),
    )
  }
})

it('removes stale successes on refresh failure and allows recovery', async () => {
  let unavailable = false
  vi.stubGlobal('fetch', async (path: string) => {
    if (unavailable) throw new Error('private')
    return Response.json(
      path === '/health/live'
        ? { status: 'alive' }
        : { status: 'ready', checks: { redis: 'up', postgres: 'up' } },
    )
  })
  const user = userEvent.setup()
  mount('/?live=1')
  expect(await screen.findByText('Ready')).toBeVisible()
  const refresh = screen.getByRole('button', { name: 'Refresh' })
  unavailable = true
  await user.click(refresh)
  expect(await screen.findByText('Health unavailable')).toBeVisible()
  expect(screen.getAllByText('Unknown')).toHaveLength(3)
  expect(screen.queryByText('private')).toBeNull()
  unavailable = false
  await user.click(refresh)
  expect(await screen.findByText('Ready')).toBeVisible()
})

it('keeps accounting disconnected by default and supports theme changes', async () => {
  const fetch = vi.fn()
  vi.stubGlobal('fetch', fetch)
  mount('/cache')
  expect(await screen.findByRole('heading', { name: 'Cache Analytics' })).toBeVisible()
  expect(screen.getByLabelText('Tenant admin API key')).toBeVisible()
  await userEvent.click(screen.getByRole('button', { name: 'Switch to light theme' }))
  expect(localStorage.getItem('cacherelay.theme')).toBe('light')
  expect(fetch).not.toHaveBeenCalled()
})
