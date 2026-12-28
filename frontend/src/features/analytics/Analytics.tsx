import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { getModels } from '../../api/chat'
import { accountingAccessMessage, authorizationStatus } from '../../api/client'
import { getUsage } from '../../api/usage'
import { ConnectKey, useWorkspace, type Session } from '../../app/session'
import { Button, Card } from '../../components/ui'
import { DashboardCharts, display } from '../overview/DashboardCharts'
import { ranges, windowData, type Summary } from '../overview/dashboard'
import { chatAttempts, groupAttempts, knownSubtotal, summarizeAttempts } from './metrics'

const descriptions = {
  cache: ['Cache Analytics', 'Cache reuse and request coordination for this tenant.'],
  providers: [
    'Provider Health',
    'Authorized aliases and observed provider activity for this tenant.',
  ],
  usage: ['Usage & Cost', 'Recorded generation, embeddings and estimated costs for this tenant.'],
} as const
type Panel = keyof typeof descriptions

export const CacheAnalytics = () => <Analytics panel="cache" />
export const ProviderHealth = () => <Analytics panel="providers" />
export const UsageCost = () => <Analytics panel="usage" />

function Analytics({ panel }: { panel: Panel }) {
  const { session, disconnect } = useWorkspace()
  const [title, detail] = descriptions[panel]
  return (
    <div className="console-stack">
      <div className="page-title">
        <div>
          <h1>{title}</h1>
          <p>{detail}</p>
        </div>
        {session && <Button onClick={disconnect}>Disconnect key</Button>}
      </div>
      {session ? (
        <>
          {panel === 'providers' && <Aliases key={session.id} session={session} />}
          <Accounting key={session.id + panel} session={session} panel={panel} />
        </>
      ) : (
        <ConnectKey admin />
      )}
    </div>
  )
}

function Aliases({ session }: { session: Session }) {
  const models = useQuery({
    queryKey: ['models', session.id],
    queryFn: ({ signal }) => getModels(session.token, signal),
  })
  return (
    <Card className="console-panel">
      <div className="console-actions">
        <h2>Authorized model aliases</h2>
        <Button onClick={() => void models.refetch()} disabled={models.isFetching}>
          Refresh aliases
        </Button>
      </div>
      <p role="status">
        {models.isPending
          ? 'Loading aliases…'
          : models.isError
            ? 'Alias discovery unavailable.'
            : models.data.length
              ? models.data.join(', ')
              : 'No authorized aliases.'}
      </p>
      <p>
        Source <code>GET /v1/models</code>. Physical models below come from observed attempts. Live
        provider availability and per-worker breaker states are unavailable to the tenant API.
      </p>
    </Card>
  )
}

function Accounting({ session, panel }: { session: Session; panel: Panel }) {
  const [range, setRange] = useState<number>(ranges[0].seconds)
  const [alias, setAlias] = useState('')
  const usage = useQuery({
    queryKey: ['analytics', session.id],
    queryFn: async ({ signal }) => {
      try {
        return { page: await getUsage(session.token, signal), denied: null }
      } catch (error) {
        // Replace the last accepted snapshot after revocation, including on later outages.
        const denied = authorizationStatus(error)
        if (denied === 403) return { denied }
        throw error
      }
    },
    refetchInterval: (query) => (query.state.data?.denied ? false : 30_000),
    staleTime: 60_000,
    gcTime: 0,
    refetchOnReconnect: false,
    refetchOnWindowFocus: false,
  })
  const page = usage.data?.page
  // The filter is also tenant data. A denial must clear it along with the snapshot.
  if (usage.data?.denied && alias) setAlias('')
  const aliases = [
    ...new Set(
      page?.entries.flatMap(({ route, alias }) => (route === 'chat' && alias ? [alias] : [])),
    ),
  ].sort()
  const base = page && windowData(page, range)
  const view = alias && page ? windowData(page, range, alias) : base

  return (
    <>
      <Card className="console-panel">
        <div className="console-actions">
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
          <label>
            Request alias{' '}
            <select value={alias} onChange={(event) => setAlias(event.target.value)}>
              <option value="">All aliases</option>
              {alias && !aliases.includes(alias) && <option>{alias}</option>}
              {aliases.map((value) => (
                <option key={value}>{value}</option>
              ))}
            </select>
          </label>
          <Button onClick={() => void usage.refetch()} disabled={usage.isFetching}>
            Refresh accounting
          </Button>
        </div>
        <p>
          Source <code>GET /v1/usage</code>. Latest 100 tenant accounting records across routes.
          Figures cover recorded chat rows. Accounting is best effort and can lag.
        </p>
        {base && page && (
          <p role="status">
            {new Date(base.start).toLocaleString()} to {new Date(page.end).toLocaleString()} · Last
            successful refresh {new Date(usage.dataUpdatedAt).toLocaleTimeString()}
            {(usage.isStale || usage.isError) && ' · Stale data'}
          </p>
        )}
        {base?.truncated && (
          <p role="status">
            The record cap cuts into this window. Counts are for the returned sample. Cache time
            intervals at the cutoff and earlier are omitted.
          </p>
        )}
        {usage.isPending && <p role="status">Loading tenant accounting…</p>}
        {usage.data?.denied && <p role="alert">{accountingAccessMessage(usage.data.denied)}</p>}
        {usage.isError && <p role="alert">Tenant accounting unavailable. Refresh to retry.</p>}
      </Card>
      {view &&
        base &&
        (view.summary.total === 0 ? (
          <p role="status">No recorded chat requests for this selection.</p>
        ) : panel === 'cache' ? (
          <CacheView summary={view.summary} bins={view.bins} />
        ) : panel === 'providers' ? (
          <ProviderView attempts={chatAttempts(view.entries)} />
        ) : (
          <UsageView attempts={chatAttempts(view.entries)} summary={view.summary} />
        ))}
    </>
  )
}

function Stats({ values }: { values: [string, string][] }) {
  return (
    <dl className="dashboard-stats">
      {values.map(([label, value]) => (
        <div className="card dashboard-stat" key={label}>
          <dt>{label}</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  )
}

function CacheView({
  summary: s,
  bins,
}: {
  summary: Summary
  bins: ReturnType<typeof windowData>['bins']
}) {
  return (
    <>
      <Stats
        values={[
          ['Exact hits', display(s.exact)],
          ['Semantic hits', display(s.semantic)],
          ['Misses', display(s.misses)],
          ['Bypasses', display(s.bypass)],
          ['Coalesced requests', display(s.coalesced)],
          ['Cache hit rate', display(s.hitRate === null ? null : s.hitRate * 100, '%')],
          [
            'Responses served without a new generation',
            display(s.exact + s.semantic + s.coalesced),
          ],
        ]}
      />
      <p>
        Counts use successful responses. Hit rate divides exact and semantic hits by hits plus
        misses. Coalesced responses are followers and are counted separately. Responses served
        without generation are a reuse count. A counterfactual provider-call estimate is
        unavailable.
      </p>
      <DashboardCharts bins={bins} cacheOnly />
      <Card className="console-panel">
        <h2>Cache diagnostics</h2>
        <p>
          Tenant-scoped lookup latency, semantic rejection reasons, expirations and invalidations
          are unavailable in accounting.
        </p>
      </Card>
    </>
  )
}

type Attempts = ReturnType<typeof chatAttempts>

function Table({ title, columns, rows }: { title: string; columns: string[]; rows: string[][] }) {
  return (
    <Card className="console-panel">
      <h2>{title}</h2>
      {rows.length ? (
        <div className="dashboard-table" role="region" aria-label={title} tabIndex={0}>
          <table aria-label={title}>
            <thead>
              <tr>
                {columns.map((name) => (
                  <th scope="col" key={name}>
                    {name}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map(([label, ...cells]) => (
                <tr key={label}>
                  <th scope="row">{label}</th>
                  {cells.map((value, i) => (
                    <td key={columns[i + 1]}>{value}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p>No recorded attempts.</p>
      )}
    </Card>
  )
}

function ProviderView({ attempts }: { attempts: Attempts }) {
  const generation = attempts.filter(({ kind }) => kind === 'generation')
  const rows = groupAttempts(generation, 'provider').map(([provider, group]) => {
    const s = summarizeAttempts(group)
    return [
      provider,
      display(s.count),
      display((100 * s.count) / generation.length, '%'),
      display(s.failures),
      display(s.cancelled),
      display(s.unknownStatuses),
      display(s.retries),
      display(s.fallback),
      display(s.p95, ' ms'),
      s.lastSuccess === null ? 'Unavailable' : new Date(s.lastSuccess).toLocaleString(),
    ]
  })
  return (
    <>
      <Table
        title="Observed generation by provider"
        columns={[
          'Provider',
          'Attempts',
          'Share of attempts',
          'Failures',
          'Cancelled',
          'Unknown outcomes',
          'Retries',
          'Fallback attempts',
          'P95 attempt latency',
          'Last successful attempt started',
        ]}
        rows={rows}
      />
      <p>
        Routing share includes retries and fallbacks. Fallback attempts count recorded dispatches on
        fallback routes. Cancellations are shown separately from provider failures. The latest
        success is scoped to this selection.
      </p>
      <Table
        title="Observed generation models"
        columns={['Model', 'Attempts']}
        rows={groupAttempts(generation, 'model').map(([model, group]) => [
          model,
          display(group.length),
        ])}
      />
    </>
  )
}

function UsageView({ attempts, summary }: { attempts: Attempts; summary: Summary }) {
  const [dimension, setDimension] = useState<'model' | 'provider'>('model')
  const s = summarizeAttempts(attempts)
  const generation = attempts.filter(({ kind }) => kind === 'generation')
  const g = summarizeAttempts(generation)
  const e = summarizeAttempts(attempts.filter(({ kind }) => kind === 'embedding'))
  function cells(summary: ReturnType<typeof summarizeAttempts>) {
    return [
      display(summary.count),
      display(summary.input),
      display(summary.output),
      knownSubtotal(summary),
      display(summary.unknown),
      summary.prices.join(', ') || 'Unavailable',
    ]
  }

  return (
    <>
      <Stats
        values={[
          ['Recorded chat requests', display(summary.total)],
          ['Input tokens across attempts', display(s.input)],
          ['Output tokens across attempts', display(s.output)],
          ['Known estimated spend', knownSubtotal(s)],
          ['Attempts with unknown price', display(s.unknown)],
          [
            'Responses served without a new generation',
            display(summary.exact + summary.semantic + summary.coalesced),
          ],
          ['Estimated cost avoidance', 'Unavailable'],
        ]}
      />
      <p>
        USD estimates use the stored prices for recorded attempts. They are independent of actual
        billing. Missing token counts make the corresponding sum unavailable. Cached response tokens
        are excluded because sums use upstream attempt records. Cost avoidance requires a matched
        baseline.
      </p>
      <Table
        title="Attempt accounting"
        columns={[
          'Kind',
          'Attempts',
          'Input tokens',
          'Output tokens',
          'Known estimated USD',
          'Unknown estimates',
          'Price versions',
        ]}
        rows={[
          ['Generation', ...cells(g)],
          ['Embedding', ...cells(e)],
        ]}
      />
      <label>
        Group generation by{' '}
        <select
          value={dimension}
          onChange={(event) => setDimension(event.target.value === 'model' ? 'model' : 'provider')}
        >
          <option value="model">Model</option>
          <option value="provider">Provider</option>
        </select>
      </label>
      <Table
        title="Generation breakdown"
        columns={[
          dimension === 'model' ? 'Model' : 'Provider',
          'Attempts',
          'Input tokens',
          'Output tokens',
          'Known estimated USD',
          'Unknown estimates',
          'Price versions',
        ]}
        rows={groupAttempts(generation, dimension).map(([label, group]) => [
          label,
          ...cells(summarizeAttempts(group)),
        ])}
      />
    </>
  )
}
