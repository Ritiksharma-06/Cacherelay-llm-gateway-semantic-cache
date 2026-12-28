import { useState } from 'react'
import type { Run } from '../../app/session'
import type { Entry } from '../../api/usage'
import { metrics } from './requestMetrics'

export function Json({
  title,
  value,
  getValue,
  text = false,
}: {
  title: string
  value?: unknown
  getValue?: () => string
  text?: boolean
}) {
  const [open, setOpen] = useState(false)
  const content = open ? (getValue ? getValue() : value) : undefined
  return (
    <details className="console-details" onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary>{title}</summary>
      {open &&
        (content == null ? (
          <p>Unavailable</p>
        ) : (
          <pre tabIndex={0} aria-label={title}>
            {text ? String(content) : JSON.stringify(content, null, 2)}
          </pre>
        ))}
    </details>
  )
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
          {response?.status === 401 && ' Disconnect and connect with a valid gateway key.'}
          {response?.status === 403 && ' Check the key permissions and selected cache mode.'}
          {response?.status === 429 && ' Wait before sending another request.'}
          {response?.status === 503 && ' Check gateway health before trying again.'}
        </p>
      )}
      <Json title="Request JSON" value={run?.submission.body} />
      <Json title="Response JSON" value={response?.json} />
      <Json title="Safe response headers" value={response?.headers} />
      <Json title="Recorded provider attempts" value={entry?.attempts} />
    </>
  )
}
