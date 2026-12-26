import { useState, type FormEvent } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { GatewayError } from '../../api/client'
import { getUsage, type Entry } from '../../api/usage'
import { Button, Card } from '../../components/ui'
import { DashboardCharts, display } from './DashboardCharts'
import { ranges, windowData } from './dashboard'

type Session = { id: string; token: string }

function denied(error: unknown) {
  return error instanceof GatewayError && (error.status === 401 || error.status === 403)
}

export function DashboardUsage() {
  const [session, setSession] = useState<Session | null>(null)
  const client = useQueryClient()
  function connect(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const value = new FormData(event.currentTarget).get('admin-key')
    event.currentTarget.reset()
    if (typeof value === 'string' && value.trim()) {
      setSession({ id: crypto.randomUUID(), token: value.trim() })
    }
  }
  function disconnect() {
    if (session) client.removeQueries({ queryKey: ['dashboard', session.id], exact: true })
    setSession(null)
  }

  return (
    <section className="dashboard-section" aria-labelledby="usage-heading">
      <div className="dashboard-heading">
        <div>
          <h2 id="usage-heading">Tenant activity</h2>
          <p>Recorded chat traffic from gateway accounting</p>
        </div>
        {session && <Button onClick={disconnect}>Disconnect key</Button>}
      </div>
      {session ? (
        <UsageView key={session.id} session={session} />
      ) : (
        <Card className="dashboard-panel">
          <form className="dashboard-connect" onSubmit={connect} autoComplete="off">
            <div>
              <label htmlFor="admin-key">Tenant admin API key</label>
              <p id="usage-help">
                Connect to view activity for this tenant. The key is held in page memory.
              </p>
            </div>
            <input
              id="admin-key"
              name="admin-key"
              type="password"
              required
              maxLength={512}
              autoComplete="off"
              spellCheck={false}
              aria-describedby="usage-help"
            />
            <Button type="submit">Connect</Button>
          </form>
        </Card>
      )}
    </section>
  )
}

function UsageView({ session }: { session: Session }) {
  const [range, setRange] = useState<number>(ranges[0].seconds)
  const usage = useQuery({
    queryKey: ['dashboard', session.id],
    queryFn: ({ signal }) => getUsage(session.token, signal),
    refetchInterval: (query) => (denied(query.state.error) ? false : 30_000),
    staleTime: 60_000,
    gcTime: 0,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  })
  if (denied(usage.error))
    return (
      <Card className="dashboard-panel" role="alert">
        {usage.error instanceof GatewayError && usage.error.status === 403
          ? 'Usage requires a tenant admin key. Disconnect and connect with an authorized key.'
          : 'The gateway rejected this key. Disconnect and connect with a valid admin key.'}
      </Card>
    )
  const page = usage.data
  const error = usage.error
  const view = page && windowData(page, range)

  return (
    <>
      <div className="dashboard-heading">
        <label>
          Time range{' '}
          <select value={range} onChange={(event) => setRange(Number(event.target.value))}>
            {ranges.map(({ label, seconds }) => (
              <option key={seconds} value={seconds}>
                {label}
              </option>
            ))}
          </select>
        </label>
        {page && (
          <p className="dashboard-note" role="status">
            Last successful refresh{' '}
            <time dateTime={new Date(usage.dataUpdatedAt).toISOString()}>
              {new Date(usage.dataUpdatedAt).toLocaleTimeString()}
            </time>
            {(error || usage.isStale) && ' · Stale data'}
          </p>
        )}
      </div>
      {error && (
        <Card className="dashboard-panel" role="alert">
          {error instanceof GatewayError && error.reason === 'invalid'
            ? 'The gateway returned an unexpected usage response.'
            : 'Tenant activity is unavailable. Refresh to try again.'}
        </Card>
      )}
      {usage.isPending && (
        <div role="status" className="dashboard-loading">
          <p>Loading tenant activity…</p>
          <div className="dashboard-stats" aria-hidden="true">
            {Array.from({ length: 5 }, (_, i) => (
              <div className="card dashboard-skeleton" key={i} />
            ))}
          </div>
        </div>
      )}
      {view && page && (
        <>
          <p className="dashboard-note">
            Source <code>GET /v1/usage</code> · {new Date(view.start).toLocaleString()} –{' '}
            {new Date(page.end).toLocaleString()} · Latest 100 accounting records across routes.
            Accounting can be delayed or incomplete.
          </p>
          {view.truncated && (
            <p className="dashboard-note">
              The record limit cuts into this range. Totals cover the returned chat records and
              incomplete chart intervals are omitted.
            </p>
          )}
          {view.summary.total === 0 && (
            <p role="status">No chat requests recorded in the available data for this range.</p>
          )}
          <MetricCards summary={view.summary} rps={view.rps} />
          {view.summary.total > 0 && <DashboardCharts bins={view.bins} />}
          <RecentActivity
            entries={view.entries.filter(({ route }) => route === 'chat').slice(0, 10)}
          />
        </>
      )}
    </>
  )
}

function MetricCards({
  summary: s,
  rps,
}: {
  summary: ReturnType<typeof windowData>['summary']
  rps: number | null
}) {
  const metrics = [
    ['Total requests', display(s.total)],
    ['Requests per second', display(rps, ' req/s')],
    ['Successful requests', display(s.success)],
    ['Failed requests', display(s.failed)],
    ['Cache hit rate', display(s.hitRate === null ? null : s.hitRate * 100, '%')],
    ['Exact cache hits', display(s.exact)],
    ['Semantic cache hits', display(s.semantic)],
    ['Cache misses', display(s.misses)],
    ['Coalesced requests', display(s.coalesced)],
    ['Upstream provider calls', display(s.calls)],
    ['P50 latency', display(s.p50, ' ms')],
    ['P95 latency', display(s.p95, ' ms')],
    ['P99 latency', display(s.p99, ' ms')],
    ['Input tokens', display(s.input)],
    ['Output tokens', display(s.output)],
    ['Estimated cost savings', 'Unavailable'],
    ['Rate-limited requests', display(s.rateLimited)],
  ]
  return (
    <>
      <dl className="dashboard-stats">
        {metrics.map(([label, value]) => (
          <div className="card dashboard-stat" key={label}>
            <dt>{label}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
      <p className="dashboard-note">
        Cache hit rate uses successful exact hits, semantic hits and misses. Provider calls count
        recorded generation attempts. Token totals include generation and embedding when reported
        for every attempt. Savings require a measured baseline.
      </p>
    </>
  )
}

function RecentActivity({ entries }: { entries: Entry[] }) {
  return (
    <Card className="dashboard-panel">
      <h3 id="recent-activity">Recent request activity</h3>
      {entries.length === 0 ? (
        <p>No recorded chat activity to display.</p>
      ) : (
        <div
          className="dashboard-table"
          role="region"
          aria-labelledby="recent-activity"
          tabIndex={0}
        >
          <table>
            <thead>
              <tr>
                <th scope="col">Request ID</th>
                <th scope="col">Time</th>
                <th scope="col">Model / provider</th>
                <th scope="col">Cache outcome</th>
                <th scope="col">Latency</th>
                <th scope="col">HTTP status</th>
              </tr>
            </thead>
            <tbody>
              {entries.map((entry) => (
                <tr key={entry.id}>
                  <td>
                    <code>{entry.id}</code>
                  </td>
                  <td>
                    <time dateTime={new Date(entry.time).toISOString()}>
                      {new Date(entry.time).toLocaleString()}
                    </time>
                  </td>
                  <td>
                    {entry.model ?? entry.alias ?? 'Unavailable'} /{' '}
                    {entry.provider ?? 'Unavailable'}
                  </td>
                  <td>{entry.cache}</td>
                  <td>{display(entry.latency, ' ms')}</td>
                  <td>{entry.status}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  )
}
