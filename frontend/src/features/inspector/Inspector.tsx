import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { GatewayError } from '../../api/client'
import { getModels } from '../../api/chat'
import { getUsage, outcomes, type Entry } from '../../api/usage'
import { ConnectKey, useWorkspace, type Run, type Session } from '../../app/session'
import { Button, Card } from '../../components/ui'
import { RunDetails } from '../playground/RunDetails'
import { elapsedDelta, metrics } from '../playground/requestMetrics'

type Row = { id: string; run?: Run; entry?: Entry }
const normalize = (id: string) => id.replaceAll('-', '').toLowerCase()

export function Inspector() {
  const { session, disconnect } = useWorkspace()
  return (
    <>
      <div className="page-title">
        <div>
          <h1>Request Inspector</h1>
          <p>
            Compare cache outcomes, latency and model responses by request ID. Tenant admins can
            match browser history to recorded provider attempts.
          </p>
        </div>
        {session && <Button onClick={disconnect}>Disconnect key</Button>}
      </div>
      {session ? <VerifiedInspection key={session.id} session={session} /> : <ConnectKey />}
    </>
  )
}

function VerifiedInspection({ session }: { session: Session }) {
  const access = useQuery({
    queryKey: ['models', session.id],
    queryFn: ({ signal }) => getModels(session.token, signal),
    staleTime: 0,
    refetchOnWindowFocus: false,
  })
  if (access.isError)
    return (
      <Card className="console-panel">
        <p role="alert">Could not verify access. Check the gateway and key.</p>
        <Button onClick={() => void access.refetch()}>Retry verification</Button>
      </Card>
    )
  if (access.isFetching || access.isPending) return <p role="status">Checking gateway access…</p>
  return <Inspection session={session} />
}

function Inspection({ session }: { session: Session }) {
  const { runs, busy, cancel } = useWorkspace()
  const [filter, setFilter] = useState('')
  const [cache, setCache] = useState('')
  const [status, setStatus] = useState('')
  const [left, setLeft] = useState('')
  const [right, setRight] = useState('')
  const usage = useQuery({
    queryKey: ['inspector', session.id],
    queryFn: async ({ signal }) => {
      try {
        return await getUsage(session.token, signal)
      } catch (error) {
        // A denial replaces the cached snapshot so a later outage cannot reveal it again.
        if (error instanceof GatewayError && error.status === 403) return null
        throw error
      }
    },
    enabled: false,
    gcTime: 0,
  })
  const denied = usage.data === null
  const remaining = new Map(
    (usage.data?.entries ?? [])
      .filter((entry) => entry.route === 'chat')
      .map((entry) => [normalize(entry.id), entry]),
  )
  const rows: Row[] = runs
    .slice()
    .reverse()
    .map((run) => {
      const key = normalize(run.response?.headers['x-request-id'] ?? '')
      const entry = remaining.get(key)
      remaining.delete(key)
      return { id: run.id, run, entry }
    })
  for (const entry of remaining.values()) rows.push({ id: entry.id, entry })
  const visible = rows.filter(({ run, entry }) => {
    const response = run?.response
    const cacheValue = response?.headers['x-cache-status'] ?? entry?.cache
    const statusValue = response?.status ?? entry?.status
    const term = filter.trim().toLowerCase()
    const requestId = normalize(term)
    return (
      (!cache || cache === cacheValue) &&
      (!status || String(statusValue ?? 'none').startsWith(status)) &&
      (!term ||
        [
          response?.headers['x-request-id'],
          entry?.id,
          run?.submission.body.model,
          entry?.alias,
          response?.model,
          entry?.model,
          entry?.provider,
          response?.headers['x-provider'],
        ].some((value) => value?.toLowerCase().includes(term)) ||
        (requestId &&
          [response?.headers['x-request-id'], entry?.id].some(
            (value) => value && normalize(value).includes(requestId),
          )))
    )
  })
  const chosenRight = rows.find(({ id }) => id === right) ?? rows[0]
  const a = rows.find(({ id }) => id === left) ?? rows.find(({ id }) => id !== chosenRight?.id)
  const b = chosenRight?.id === a?.id ? rows.find(({ id }) => id !== a?.id) : chosenRight

  return (
    <div className="console-stack">
      <Card className="console-panel">
        <h2>Request comparison</h2>
        <p>
          Browser elapsed includes transport and response decoding. Server processing comes from
          accounting. Response tokens can describe a cached completion. Failed requests can carry a
          cache status before any provider work.
        </p>
        {a && b ? (
          <>
            <div className="console-columns">
              <Selector
                label="Baseline"
                rows={rows}
                selected={a}
                choose={(id) => {
                  setLeft(id)
                  setRight(id === b.id ? a.id : b.id)
                }}
              />
              <Selector
                label="Comparison"
                rows={rows}
                selected={b}
                choose={(id) => {
                  setRight(id)
                  setLeft(id === a.id ? b.id : a.id)
                }}
              />
            </div>
            <Comparison a={a} b={b} />
          </>
        ) : (
          <p>
            Two requests are required for comparison.{' '}
            <Link className="text-accent underline" to="/playground">
              Send requests in the playground
            </Link>
            .
          </p>
        )}
      </Card>
      <Card className="console-panel">
        <div className="console-actions">
          <h2>Request records</h2>
          <Button disabled={usage.isFetching} onClick={() => void usage.refetch()}>
            {usage.isFetching ? 'Loading accounting…' : 'Refresh server accounting'}
          </Button>
        </div>
        <p>
          Browser history holds the last 20 results in memory. Admin accounting reads up to 100
          recent records across routes and may be delayed or incomplete.
        </p>
        {busy && (
          <div className="console-actions">
            <p role="status">Playground requests are still running.</p>
            <Button onClick={cancel}>Cancel requests</Button>
          </div>
        )}
        {(denied || usage.error) && (
          <p role="alert">
            {denied
              ? 'Server accounting requires a valid tenant admin key.'
              : usage.data
                ? 'Accounting refresh failed. Showing the last successful response.'
                : 'Server accounting is unavailable. Refresh to try again.'}
          </p>
        )}
        <div className="console-fields">
          <label>
            Request ID, model or provider
            <input type="search" value={filter} onChange={(e) => setFilter(e.target.value)} />
          </label>
          <label>
            Cache outcome
            <select value={cache} onChange={(e) => setCache(e.target.value)}>
              <option value="">All outcomes</option>
              {outcomes.map((outcome) => (
                <option key={outcome}>{outcome}</option>
              ))}
            </select>
          </label>
          <label>
            HTTP status
            <select value={status} onChange={(e) => setStatus(e.target.value)}>
              <option value="">All statuses</option>
              <option value="2">2xx</option>
              <option value="4">4xx</option>
              <option value="5">5xx</option>
              <option value="none">No response</option>
            </select>
          </label>
        </div>
        {!visible.length && (
          <p role="status">{rows.length ? 'No matching requests.' : 'No request records yet.'}</p>
        )}
        {visible.map(({ id, run, entry }) => (
          <details key={id} className="console-details">
            <summary>
              {run?.submission.label ?? entry?.alias ?? 'Recorded chat'} ·{' '}
              {run?.response?.status ?? entry?.status ?? 'No HTTP response'} ·{' '}
              {run?.response?.headers['x-cache-status'] ?? entry?.cache ?? 'Unknown cache status'}
            </summary>
            <RunDetails run={run} entry={entry} />
          </details>
        ))}
      </Card>
    </div>
  )
}

function Selector({
  label,
  rows,
  selected,
  choose,
}: {
  label: string
  rows: Row[]
  selected: Row
  choose: (id: string) => void
}) {
  return (
    <label>
      {label}
      <select value={selected.id} onChange={(e) => choose(e.target.value)}>
        {rows.map(({ id, run, entry }) => (
          <option key={id} value={id}>
            {run?.submission.label ?? entry?.alias ?? 'Recorded chat'} ·{' '}
            {(run?.response?.headers['x-request-id'] ?? entry?.id ?? id).slice(0, 8)}
          </option>
        ))}
      </select>
    </label>
  )
}

function Comparison({ a, b }: { a: Row; b: Row }) {
  const left = metrics(a.run, a.entry)
  const right = metrics(b.run, b.entry)
  return (
    <>
      <div
        className="dashboard-table console-comparison"
        tabIndex={0}
        role="region"
        aria-label="Request comparison"
      >
        <table>
          <thead>
            <tr>
              <th scope="col">Measurement</th>
              <th scope="col">Baseline</th>
              <th scope="col">Comparison</th>
            </tr>
          </thead>
          <tbody>
            {(Object.keys(left) as (keyof typeof left)[]).map((key) => (
              <tr key={key}>
                <th scope="row">{key}</th>
                <td>{left[key] ?? 'Unavailable'}</td>
                <td>{right[key] ?? 'Unavailable'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p>
        Comparison minus baseline · Client {elapsedDelta(a.run?.elapsed, b.run?.elapsed)} · Server{' '}
        {elapsedDelta(a.entry?.latency, b.entry?.latency)}
      </p>
    </>
  )
}
