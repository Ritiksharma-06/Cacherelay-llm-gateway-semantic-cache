import type { Run } from '../../app/session'
import type { Entry } from '../../api/usage'

export function Json({
  title,
  value,
  text = false,
}: {
  title: string
  value: unknown
  text?: boolean
}) {
  return (
    <details className="console-details">
      <summary>{title}</summary>
      {value == null ? (
        <p>Unavailable</p>
      ) : (
        <pre tabIndex={0} aria-label={title}>
          {text ? String(value) : JSON.stringify(value, null, 2)}
        </pre>
      )}
    </details>
  )
}

export function ms(value?: number) {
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

export function RunDetails({ run, entry }: { run?: Run; entry?: Entry }) {
  const response = run?.response
  const id = response?.headers['x-request-id'] ?? entry?.id
  return (
    <>
      {run && <h3>{run.submission.label}</h3>}
      <dl className="console-metrics">
        {Object.entries({
          'Request ID': id,
          ...(run ? { 'Browser started': new Date(run.started).toISOString() } : {}),
          ...(entry ? { 'Server started': new Date(entry.time).toISOString() } : {}),
          ...metrics(run, entry),
        }).map(([label, value]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>
              {label === 'Cache outcome' && value ? (
                <span className="console-outcome" data-outcome={value}>
                  {value}
                </span>
              ) : (
                (value ?? 'Unavailable')
              )}
            </dd>
          </div>
        ))}
      </dl>
      {(response?.error || run?.failure) && (
        <p role="status" className="console-error">
          {response?.error ?? run?.failure}
        </p>
      )}
      <Json title="Request JSON" value={run?.submission.body} />
      <Json title="Response JSON" value={response?.json} />
      <Json title="Safe response headers" value={response?.headers} />
      <Json title="Recorded provider attempts" value={entry?.attempts} />
    </>
  )
}
