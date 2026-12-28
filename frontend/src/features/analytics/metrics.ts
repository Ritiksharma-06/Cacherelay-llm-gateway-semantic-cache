import { estimatedUsdUnits, type Attempt, type Entry } from '../../api/usage'

export function summarizeAttempts(attempts: Attempt[]) {
  function tokens(key: 'input' | 'output') {
    const total = attempts.reduce((sum, attempt) => sum + (attempt[key] ?? 0), 0)
    return attempts.some((attempt) => attempt[key] === null) || !Number.isSafeInteger(total)
      ? null
      : total
  }

  const known = attempts.reduce(
    (sum, attempt) =>
      sum + (attempt.estimatedUsd == null ? 0n : estimatedUsdUnits(attempt.estimatedUsd)),
    0n,
  )
  const unknown = attempts.filter((attempt) => attempt.estimatedUsd == null).length
  const success = attempts.filter((attempt) => attempt.status === 'success')
  const latency = attempts
    .flatMap(({ latencyMs }) => (latencyMs === undefined ? [] : [latencyMs]))
    .sort((a, b) => a - b)
  return {
    count: attempts.length,
    input: tokens('input'),
    output: tokens('output'),
    known,
    unknown,
    prices: [
      ...new Set(attempts.flatMap(({ priceVersion }) => (priceVersion ? [priceVersion] : []))),
    ].sort(),
    failures: attempts.filter(
      ({ status }) => status && status !== 'success' && status !== 'cancelled',
    ).length,
    cancelled: attempts.filter(({ status }) => status === 'cancelled').length,
    unknownStatuses: attempts.filter(({ status }) => !status).length,
    retries: attempts.filter(({ retry }) => retry).length,
    fallback: attempts.filter(({ fallback }) => fallback).length,
    p95: latency[Math.ceil(latency.length * 0.95) - 1] ?? null,
    lastSuccess: success.length ? Math.max(...success.map(({ started }) => started)) : null,
  }
}

export function chatAttempts(entries: Entry[]) {
  return entries.filter(({ route }) => route === 'chat').flatMap(({ attempts }) => attempts)
}

export function groupAttempts(attempts: Attempt[], dimension: 'provider' | 'model') {
  const grouped = new Map<string, Attempt[]>()
  for (const attempt of attempts) {
    const label = attempt[dimension] ?? 'Unavailable'
    const group = grouped.get(label) ?? []
    group.push(attempt)
    grouped.set(label, group)
  }
  return [...grouped.entries()].sort(([a], [b]) => a.localeCompare(b))
}

export function usd(amount: bigint) {
  const decimal = amount.toString().padStart(13, '0')
  return '$' + decimal.slice(0, -12) + '.' + decimal.slice(-12).replace(/0{0,10}$/, '')
}

export function knownSubtotal(summary: ReturnType<typeof summarizeAttempts>) {
  return summary.count > 0 && summary.count === summary.unknown ? 'Unavailable' : usd(summary.known)
}
