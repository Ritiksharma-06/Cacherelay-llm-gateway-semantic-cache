type Endpoint = '/health/live' | '/health/ready'

export class GatewayError extends Error {
  constructor(public readonly reason: 'timeout' | 'network' | 'http' | 'invalid') {
    super(reason)
  }
}

export async function get<T>(
  path: Endpoint,
  parse: (status: number, body: unknown) => T,
  signal: AbortSignal,
): Promise<T> {
  const controller = new AbortController()
  const timeout = setTimeout(() => controller.abort(), 5000)
  const cancel = () => controller.abort()
  signal.addEventListener('abort', cancel, { once: true })
  try {
    signal.throwIfAborted()
    const response = await fetch(path, {
      headers: { Accept: 'application/json' },
      credentials: 'omit',
      cache: 'no-store',
      redirect: 'error',
      signal: controller.signal,
    })
    if (!response.ok && !(path === '/health/ready' && response.status === 503)) {
      throw new GatewayError('http')
    }
    return parse(response.status, await response.json())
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
