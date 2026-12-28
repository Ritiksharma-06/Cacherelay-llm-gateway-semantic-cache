import { expect, it, vi } from 'vitest'
import { commands, sendChat, validate, type Submission } from './chat'

const token = 'private-gateway-key'
const job: Submission = {
  label: 'Exact',
  mode: 'exact',
  body: {
    model: 'fake-chat',
    messages: [{ role: 'user', content: "It's a test" }],
    max_tokens: 64,
    temperature: 0,
    top_p: 1,
  },
}

it('sends a supported chat body with the selected cache header and decodes the safe response', async () => {
  const fetch = vi.fn(async () =>
    Response.json(
      {
        id: 'chatcmpl-example',
        object: 'chat.completion',
        created: 123,
        model: 'fake-v1',
        choices: [
          { index: 0, message: { role: 'assistant', content: token }, finish_reason: 'stop' },
        ],
        usage: { prompt_tokens: 3, completion_tokens: 1, total_tokens: 4 },
      },
      {
        headers: {
          'x-request-id': 'a'.repeat(32),
          'x-cache-status': 'EXACT_HIT',
          'x-provider': 'fake',
          'set-cookie': 'private',
          traceparent: 'private',
        },
      },
    ),
  )
  vi.stubGlobal('fetch', fetch)
  const result = await sendChat(job, token, new AbortController().signal)
  expect(fetch).toHaveBeenCalledWith(
    '/v1/chat/completions',
    expect.objectContaining({
      method: 'POST',
      body: JSON.stringify(job.body),
      credentials: 'omit',
      headers: expect.objectContaining({
        'X-Cache-Mode': 'exact',
        Authorization: 'Bearer ' + token,
      }),
    }),
  )
  expect(result).toMatchObject({
    status: 200,
    model: 'fake-v1',
    tokens: '3 input / 1 output',
    headers: {
      'x-request-id': 'a'.repeat(32),
      'x-cache-status': 'EXACT_HIT',
      'x-provider': 'fake',
    },
  })
  expect(Object.keys(result.headers)).toHaveLength(3)
  expect(JSON.stringify(result.json)).toContain('[redacted]')
  expect(JSON.stringify(result)).not.toContain(token)
})

it.each([401, 403, 429, 503])(
  'preserves HTTP %s and the gateway error envelope',
  async (status) => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        Response.json(
          {
            error: {
              message: 'Request denied',
              type: 'permission_error',
              code: 'denied',
            },
          },
          { status },
        ),
      ),
    )
    const result = await sendChat({ ...job, mode: 'semantic' }, token, new AbortController().signal)
    expect(result.status).toBe(status)
    expect(result.error).toContain('permission_error')
  },
)

it('rejects invalid parameters before sending and drops unexpected response bodies', async () => {
  const fetch = vi.fn(async () => Response.json({ internal: 'raw exception' }, { status: 500 }))
  vi.stubGlobal('fetch', fetch)
  const signal = new AbortController().signal
  await expect(
    sendChat({ ...job, body: { ...job.body, top_p: 0 } }, token, signal),
  ).rejects.toThrow('invalid')
  expect(fetch).not.toHaveBeenCalled()
  const result = await sendChat({ ...job, mode: 'off' }, token, signal)
  expect(result).toMatchObject({
    status: 500,
    json: null,
    error: 'Gateway returned an unexpected error response.',
  })
})

it('redacts the bearer from nested request exports and quotes user text', () => {
  const unsafe: Submission = {
    ...job,
    body: { ...job.body, messages: [{ role: 'user', content: "It's " + token }] },
  }
  expect(validate(unsafe, token)).toContain('Remove API keys')
  const exported = commands(unsafe, 'http://localhost:5173', token)
  expect(JSON.stringify(exported)).not.toContain(token)
  expect(exported.curl).toContain('YOUR_GATEWAY_API_KEY')
  expect(exported.curl).toContain("'\"'\"'")
  expect(exported.powershell).toContain("It''s")
})

it('discards an echoed credential header and fields outside the gateway error contract', async () => {
  const otherKey = 'cr_' + 'a'.repeat(16) + '.' + 'b'.repeat(43)
  vi.stubGlobal('fetch', async () =>
    Response.json(
      {
        error: { code: 'forbidden', type: 'permission_error', message: otherKey, trace: 'private' },
        trace: 'private',
      },
      { status: 403, headers: { 'x-provider': otherKey, 'x-cache-status': 'BYPASS' } },
    ),
  )
  const result = await sendChat(job, token, new AbortController().signal)
  expect(result.headers).toEqual({ 'x-cache-status': 'BYPASS' })
  expect(result.json).toEqual({
    error: { code: 'forbidden', type: 'permission_error', message: '[redacted]' },
  })
})

it('rejects inconsistent completion usage before displaying token counts', async () => {
  vi.stubGlobal('fetch', async () =>
    Response.json({
      id: 'chatcmpl-example',
      object: 'chat.completion',
      created: 123,
      model: 'fake-v1',
      choices: [{ index: 0, message: { role: 'assistant', content: 'ok' }, finish_reason: 'stop' }],
      usage: { prompt_tokens: 3, completion_tokens: 1, total_tokens: 3 },
    }),
  )
  const result = await sendChat(job, token, new AbortController().signal)
  expect(result.error).toBe('Unexpected completion response.')
  expect(result.tokens).toBeUndefined()
})

it('honors cancellation if decoding settles after the abort', async () => {
  const cancel = new AbortController()
  vi.stubGlobal('fetch', async () => ({
    status: 200,
    headers: new Headers(),
    json: async () => {
      cancel.abort()
      return {}
    },
  }))
  await expect(sendChat(job, token, cancel.signal)).rejects.toMatchObject({ name: 'AbortError' })
})
