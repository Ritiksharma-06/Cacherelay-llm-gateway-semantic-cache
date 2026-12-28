import { act, fireEvent, render, screen } from '@testing-library/react'
import { QueryClientProvider } from '@tanstack/react-query'
import { expect, it, vi } from 'vitest'
import { demoJobs } from '../features/demo/scenarios'
import { createQueryClient } from './query'
import { SessionProvider, useWorkspace } from './session'

function Controls() {
  const { connect, execute, runs, busy } = useWorkspace()
  return (
    <>
      <button onClick={() => connect('fixture-key')}>Connect</button>
      <button
        onClick={() =>
          void execute(
            demoJobs('exact').map((job) => ({ ...job, experiment: 'fixture' })),
            false,
            15_000,
          )
        }
        disabled={busy}
      >
        Start
      </button>
      {runs.map(({ id, failure }) => (
        <p key={id}>{failure}</p>
      ))}
    </>
  )
}

it('stops serial dispatch at the total lab deadline and reports the timeout', async () => {
  vi.useFakeTimers()
  try {
    const fetch = vi.fn(async (path: string, init: RequestInit) => {
      if (path === '/v1/models') {
        return Response.json({ object: 'list', data: [{ object: 'model', id: 'fake-chat' }] })
      }
      return new Promise<Response>((_, reject) => {
        init.signal?.addEventListener('abort', () => reject(init.signal?.reason), { once: true })
      })
    })
    vi.stubGlobal('fetch', fetch)
    render(
      <QueryClientProvider client={createQueryClient()}>
        <SessionProvider>
          <Controls />
        </SessionProvider>
      </QueryClientProvider>,
    )
    fireEvent.click(screen.getByRole('button', { name: 'Connect' }))
    fireEvent.click(screen.getByRole('button', { name: 'Start' }))
    await act(() => vi.advanceTimersByTimeAsync(14_999))
    expect(screen.getByRole('button', { name: 'Start' })).toBeDisabled()
    await act(() => vi.advanceTimersByTimeAsync(1))
    expect(screen.getByText('Browser run budget expired')).toBeVisible()
    expect(screen.getByRole('button', { name: 'Start' })).toBeEnabled()
    expect(fetch.mock.calls.map(([path]) => path)).toEqual(['/v1/models', '/v1/chat/completions'])
  } finally {
    vi.useRealTimers()
  }
})
