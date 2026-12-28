import { QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { expect, it, vi } from 'vitest'
import { createQueryClient } from '../../app/query'
import { SessionProvider, maxBatch, useWorkspace } from '../../app/session'
import type { Submission } from '../../api/chat'
import { Playground } from './Playground'

function mount(view = <Playground />) {
  return render(
    <QueryClientProvider client={createQueryClient()}>
      <MemoryRouter>
        <SessionProvider>{view}</SessionProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}
const job: Submission = {
  label: 'Test',
  mode: 'exact',
  body: {
    model: 'fake-chat',
    messages: [{ role: 'user', content: 'test' }],
    max_tokens: 64,
    temperature: 0,
    top_p: 1,
  },
}

it('discovers configured models and sends the selected mode', async () => {
  const fetch = vi.fn(async (path: string) =>
    path === '/v1/models'
      ? Response.json({ object: 'list', data: [{ object: 'model', id: 'fake-chat' }] })
      : Response.json(
          { error: { type: 'permission_error', message: 'Permission denied', code: 'forbidden' } },
          { status: 403 },
        ),
  )
  vi.stubGlobal('fetch', fetch)
  mount()
  fireEvent.change(screen.getByLabelText('Gateway API key'), { target: { value: 'test-key' } })
  fireEvent.click(screen.getByRole('button', { name: 'Connect' }))
  await screen.findByRole('option', { name: 'fake-chat' })
  fireEvent.change(screen.getByLabelText('Prompt'), { target: { value: 'test' } })
  fireEvent.change(screen.getByLabelText('Cache mode'), { target: { value: 'semantic' } })
  fireEvent.click(screen.getByRole('button', { name: 'Send request' }))
  expect(await screen.findByText(/^permission_error/)).toBeVisible()
  expect(fetch).toHaveBeenLastCalledWith(
    '/v1/chat/completions',
    expect.objectContaining({
      headers: expect.objectContaining({ 'X-Cache-Mode': 'semantic' }),
    }),
  )
})

it('bounds concurrent execution and aborts all pending requests with cancellation feedback', async () => {
  const fetch = vi.fn(
    (_path: string, options: RequestInit) =>
      new Promise<Response>((_, reject) => {
        options.signal?.addEventListener('abort', () =>
          reject(new DOMException('Aborted', 'AbortError')),
        )
      }),
  )
  vi.stubGlobal('fetch', fetch)
  function Harness() {
    const { connect, execute, cancel, runs, busy } = useWorkspace()
    return (
      <>
        <button onClick={() => connect('test-key')}>Connect</button>
        <button
          onClick={() =>
            execute(
              Array.from({ length: maxBatch + 1 }, () => job),
              true,
            )
          }
        >
          Oversized
        </button>
        <button
          onClick={() => {
            execute([job, job, job], true)
            execute([job])
          }}
        >
          Execute twice
        </button>
        <button onClick={cancel}>Cancel</button>
        <output>{busy ? 'Busy' : runs.map(({ failure }) => failure).join(', ')}</output>
      </>
    )
  }
  mount(<Harness />)
  fireEvent.click(screen.getByText('Connect'))
  fireEvent.click(screen.getByText('Oversized'))
  expect(fetch).not.toHaveBeenCalled()
  fireEvent.click(screen.getByText('Execute twice'))
  expect(fetch).toHaveBeenCalledTimes(3)
  expect(screen.getByText('Busy')).toBeVisible()
  await act(async () => fireEvent.click(screen.getByText('Cancel')))
  await waitFor(() =>
    expect(screen.getByRole('status')).toHaveTextContent(
      'Cancelled in browser, Cancelled in browser, Cancelled in browser',
    ),
  )
})

it('removes stale aliases on discovery failure and recovers without sending to a different alias', async () => {
  const listing = (...ids: string[]) =>
    Response.json({ object: 'list', data: ids.map((id) => ({ object: 'model', id })) })
  const fetch = vi
    .fn()
    .mockImplementationOnce(async () => listing('fake-chat', 'other-model'))
    .mockImplementationOnce(async () => Response.json({}, { status: 403 }))
    .mockImplementationOnce(async () => listing('fake-chat'))
  vi.stubGlobal('fetch', fetch)
  mount()
  fireEvent.change(screen.getByLabelText('Gateway API key'), { target: { value: 'test-key' } })
  fireEvent.click(screen.getByRole('button', { name: 'Connect' }))
  expect(screen.getByRole('status')).toHaveTextContent('Loading configured models')
  await screen.findByRole('option', { name: 'other-model' })
  fireEvent.change(screen.getByLabelText('Model'), { target: { value: 'other-model' } })
  fireEvent.change(screen.getByLabelText('Prompt'), { target: { value: 'preserve my draft' } })
  fireEvent.click(screen.getByRole('button', { name: 'Refresh models' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('HTTP 403')
  expect(screen.queryByRole('option', { name: 'other-model' })).toBeNull()
  expect(screen.getByRole('button', { name: 'Send request' })).toBeDisabled()
  fireEvent.click(screen.getByRole('button', { name: 'Retry model discovery' }))
  await screen.findByRole('option', { name: 'fake-chat' })
  expect(screen.getByLabelText('Model')).toHaveValue('')
  expect(screen.getByLabelText('Prompt')).toHaveValue('preserve my draft')
  expect(screen.getByRole('button', { name: 'Send request' })).toBeDisabled()
  fireEvent.change(screen.getByLabelText('Model'), { target: { value: 'fake-chat' } })
  expect(screen.getByRole('button', { name: 'Send request' })).toBeEnabled()
})
