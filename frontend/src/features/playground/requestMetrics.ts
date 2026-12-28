import type { Run } from '../../app/session'
import type { Entry } from '../../api/usage'

function ms(value?: number) {
  return value === undefined ? 'Unavailable' : value.toFixed(1) + ' ms'
}

export function metrics(run?: Run, entry?: Entry) {
  const response = run?.response
  return {
    'HTTP status': response?.status ?? entry?.status,
    'Requested cache mode': run?.submission.mode,
    'Cache outcome': response?.headers['x-cache-status'] ?? entry?.cache,
    'Client elapsed': run && ms(run.elapsed),
    'Server processing': entry && ms(entry.latency),
    'Requested alias': run?.submission.body.model ?? entry?.alias,
    'Resolved model':
      response?.model ?? (entry?.model === 'unrecognized' ? undefined : entry?.model),
    Provider: response?.headers['x-provider'] ?? entry?.provider,
    'Recorded generation attempts': entry?.attempts.filter(
      (attempt) => attempt.kind === 'generation',
    ).length,
    'Recorded embedding attempts': entry?.attempts.filter((attempt) => attempt.kind === 'embedding')
      .length,
    'Response tokens': response?.tokens,
    'Recorded attempt tokens': entry?.attempts.length
      ? entry.attempts
          .map(
            ({ kind, input, output }) =>
              kind + ' ' + (input ?? '?') + ' input / ' + (output ?? '?') + ' output',
          )
          .join(' · ')
      : undefined,
  }
}

export function elapsedDelta(a?: number, b?: number) {
  if (a === undefined || b === undefined) return 'Unavailable'
  const delta = b - a
  return (delta > 0 ? '+' : '') + ms(delta)
}
