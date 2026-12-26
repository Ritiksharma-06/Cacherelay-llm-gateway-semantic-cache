import { GatewayError, get, record } from './client'

type Check = 'up' | 'down'
export type Readiness = {
  status: 'ready' | 'not_ready'
  checks: { redis: Check; postgres: Check }
}

function check(value: unknown): value is Check {
  return value === 'up' || value === 'down'
}

function parseReady(code: number, body: unknown): Readiness {
  if (record(body) && record(body.checks)) {
    const { redis, postgres } = body.checks
    if (check(redis) && check(postgres)) {
      const ready = redis === 'up' && postgres === 'up'
      const status = ready ? 'ready' : 'not_ready'
      if (body.status === status && code === (ready ? 200 : 503)) {
        return { status, checks: { redis, postgres } }
      }
    }
  }
  throw new GatewayError('invalid')
}

function parseLive(code: number, body: unknown): 'alive' {
  if (code === 200 && record(body) && body.status === 'alive') return 'alive'
  throw new GatewayError('invalid')
}

export const health = {
  live: (signal: AbortSignal) => get('/health/live', parseLive, signal),
  ready: (signal: AbortSignal) => get('/health/ready', parseReady, signal),
}
