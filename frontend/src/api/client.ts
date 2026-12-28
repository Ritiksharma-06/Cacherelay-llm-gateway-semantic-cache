type Endpoint = '/health/live' | '/health/ready' | '/v1/usage?limit=100' | '/v1/models'
type Operation =
  | { path: Endpoint; bearer?: string }
  | { path: '/v1/chat/completions'; bearer: string; body: string; mode: string }

export class GatewayError extends Error {
  constructor(
    public readonly reason: 'timeout' | 'network' | 'http' | 'invalid',
    public readonly status?: number,
  ) {
    super(reason)
  }
}

export function authorizationStatus(error: unknown): 401 | 403 | null {
  if (error instanceof GatewayError && (error.status === 401 || error.status === 403))
    return error.status
  return null
}

export function accountingAccessMessage(status: 401 | 403) {
  return status === 403
    ? 'Usage requires a tenant admin key. Disconnect and connect with a key that has admin access.'
    : 'The gateway rejected this key. Disconnect and connect with a valid key.'
}

export async function get<T>(
  path: Endpoint,
  parse: (status: number, body: unknown) => T,
  signal: AbortSignal,
  bearer?: string,
): Promise<T> {
  return gateway({ path, bearer }, signal, async (response) => {
    if (!response.ok && !(path === '/health/ready' && response.status === 503)) {
      throw new GatewayError('http', response.status)
    }
    return parse(response.status, await response.json())
  })
}

export async function gateway<T>(
  operation: Operation,
  signal: AbortSignal,
  read: (response: Response) => Promise<T>,
): Promise<T> {
  if (import.meta.env.MODE === 'public') throw new GatewayError('network')
  const { path, bearer } = operation
  const chat = operation.path === '/v1/chat/completions' ? operation : null
  const controller = new AbortController()
  const timeout = setTimeout(() => controller.abort(), chat ? 65_000 : 5000)
  const cancel = () => controller.abort()
  signal.addEventListener('abort', cancel, { once: true })
  try {
    signal.throwIfAborted()
    const response = await fetch(path, {
      ...(chat ? { method: 'POST', body: chat.body } : {}),
      headers: {
        Accept: 'application/json',
        ...(bearer ? { Authorization: 'Bearer ' + bearer } : {}),
        ...(chat ? { 'Content-Type': 'application/json', 'X-Cache-Mode': chat.mode } : {}),
      },
      credentials: 'omit',
      cache: 'no-store',
      redirect: 'error',
      signal: controller.signal,
    })
    const result = await read(response)
    controller.signal.throwIfAborted()
    return result
  } catch (error) {
    signal.throwIfAborted()
    if (controller.signal.aborted) throw new GatewayError('timeout')
    if (error instanceof GatewayError) throw error
    throw new GatewayError(error instanceof SyntaxError ? 'invalid' : 'network')
  } finally {
    clearTimeout(timeout)
    signal.removeEventListener('abort', cancel)
  }
}

export function record(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}
