import { GatewayError, get, record } from './client'

export const usagePath = '/v1/usage?limit=100'

export const outcomes = ['EXACT_HIT', 'SEMANTIC_HIT', 'MISS', 'COALESCED', 'BYPASS'] as const
export type Outcome = (typeof outcomes)[number]
export type Attempt = {
  kind: 'generation' | 'embedding'
  started: number
  input: number | null
  output: number | null
  provider?: string
  model?: string
  status?: string
  latencyMs?: number
  retry?: boolean
  fallback?: boolean
  estimatedUsd?: string | null
  priceVersion?: string
}

export type Entry = {
  id: string
  time: number
  route: string
  alias: string | null
  provider: string | null
  model: string | null
  cache: Outcome
  status: number
  latency: number
  attempts: Attempt[]
}

export type Usage = {
  start: number
  end: number
  capped: boolean
  entries: Entry[]
}

function invalid(): never {
  throw new GatewayError('invalid')
}

function timestamp(value: unknown) {
  if (typeof value !== 'string' || !/(Z|[+-]\d{2}:\d{2})$/.test(value)) return invalid()
  const time = Date.parse(value)
  return Number.isFinite(time) ? time : invalid()
}

function nullableText(value: unknown, max: number) {
  if (value === null || (typeof value === 'string' && value.length <= max)) return value
  return invalid()
}

function tokens(value: unknown) {
  if (value === null) return null
  if (typeof value === 'number' && Number.isSafeInteger(value) && value >= 0) return value
  return invalid()
}

function parseAttempt(value: unknown): Attempt {
  if (!record(value) || (value.kind !== 'generation' && value.kind !== 'embedding'))
    return invalid()
  return {
    kind: value.kind,
    started: timestamp(value.started_at),
    input: tokens(value.tokens_in),
    output: tokens(value.tokens_out),
    provider:
      value.provider === undefined ? undefined : (nullableText(value.provider, 32) ?? undefined),
    model: value.model === undefined ? undefined : (nullableText(value.model, 256) ?? undefined),
    status: value.status === undefined ? undefined : (nullableText(value.status, 64) ?? undefined),
    latencyMs:
      typeof value.latency_ms === 'number' &&
      Number.isFinite(value.latency_ms) &&
      value.latency_ms >= 0
        ? value.latency_ms
        : undefined,
    retry: typeof value.retry === 'boolean' ? value.retry : undefined,
    fallback: typeof value.fallback === 'boolean' ? value.fallback : undefined,
    estimatedUsd: cost(value.estimated_usd),
    priceVersion:
      value.price_version === undefined
        ? undefined
        : (nullableText(value.price_version, 64) ?? undefined),
  }
}

// PostgreSQL Numeric(26,12), serialized by Pydantic as a decimal string.
function cost(value: unknown) {
  if (value === undefined || value === null) return null
  if (typeof value !== 'string') return invalid()
  estimatedUsdUnits(value)
  return value
}

export function estimatedUsdUnits(value: string) {
  const match = /^(\d{1,14})(?:\.(\d{1,12}))?(?:[Ee]-(\d{1,2}))?$/.exec(value)
  if (!match) return invalid()
  const [, whole, fraction = '', exponent = '0'] = match
  const scale = 12 - fraction.length - Number(exponent)
  if (scale < 0) return invalid()
  return BigInt(whole + fraction + '0'.repeat(scale))
}

function parseEntry(value: unknown): Entry {
  if (!record(value)) return invalid()
  const { request_id, route, status, latency_ms, attempts } = value
  const cache = outcomes.find((outcome) => outcome === value.cache_outcome)
  if (
    typeof request_id !== 'string' ||
    !/^[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12}$/i.test(request_id) ||
    typeof route !== 'string' ||
    route.length > 32 ||
    typeof status !== 'number' ||
    !Number.isInteger(status) ||
    status < 100 ||
    status > 599 ||
    typeof latency_ms !== 'number' ||
    !Number.isFinite(latency_ms) ||
    latency_ms < 0 ||
    !cache ||
    !Array.isArray(attempts) ||
    attempts.length > 7
  )
    return invalid()
  return {
    id: request_id,
    time: timestamp(value.created_at),
    route,
    alias: nullableText(value.route_alias, 64),
    provider: nullableText(value.provider, 32),
    model: nullableText(value.model, 256),
    cache,
    status,
    latency: latency_ms,
    attempts: attempts.map(parseAttempt),
  }
}

export function parseUsage(code: number, body: unknown): Usage {
  if (
    code !== 200 ||
    !record(body) ||
    !Array.isArray(body.requests) ||
    body.requests.length > 100 ||
    body.request_count !== body.requests.length ||
    (body.next_cursor !== null &&
      (typeof body.next_cursor !== 'string' || !body.next_cursor || body.requests.length !== 100))
  )
    return invalid()
  const start = timestamp(body.start)
  const end = timestamp(body.end)
  const entries = body.requests.map(parseEntry)
  if (
    end <= start ||
    new Set(entries.map(({ id }) => id)).size !== entries.length ||
    entries.some(
      ({ time }, i) => time < start || time > end || (i > 0 && time > entries[i - 1]!.time),
    )
  )
    return invalid()
  return { start, end, entries, capped: body.next_cursor !== null }
}

export function getUsage(token: string, signal: AbortSignal) {
  return get(usagePath, parseUsage, signal, token)
}
