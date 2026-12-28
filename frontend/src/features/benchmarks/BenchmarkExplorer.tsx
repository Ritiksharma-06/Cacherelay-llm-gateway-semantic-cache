import { useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Card } from '../../components/ui'
import { display } from '../overview/DashboardCharts'
import campaign from './hardened.json'

const variants = {
  A: 'Caching off',
  B: 'Exact only (harness)',
  C: 'Exact and single-flight',
  D: 'Exact, single-flight and approved FAQ',
}

const workloads: Record<string, string> = {
  mixed:
    '25 exact repeats and 35 paraphrases. The remaining 40 slots are unique requests, with 12 slots reserved for cold seeds when starting cold.',
  exact: 'Repeated requests drawn from ten exact anchors.',
  paraphrase: 'Approved FAQ paraphrases and unique requests.',
  negative: 'Hard negative pairs exercise semantic rejection.',
  unique: 'Each request has unique text.',
  burst: 'Concurrent requests repeat a cold key.',
  quota: 'Concurrent short burst against a quota of two admissions.',
}

const money = (value: string | null) => (value === null ? 'Unavailable' : 'USD ' + value)
type Run = (typeof campaign.runs)[number]

export function BenchmarkExplorer() {
  const [search, setSearch] = useSearchParams()
  const requested = search.get('workload')
  const workload = requested && Object.hasOwn(workloads, requested) ? requested : 'mixed'
  const [workers, setWorkers] = useState('all')
  const [warmth, setWarmth] = useState('all')
  const [source, setSource] = useState('')
  const runs = campaign.runs.filter(
    (run) =>
      run.workload === workload &&
      (workers === 'all' || String(run.replicas) === workers) &&
      (warmth === 'all' || (warmth === 'warm') === run.warm),
  )
  const selected = runs.find((run) => run.source === source) ?? runs[0]
  return (
    <div className="console-stack">
      <div className="page-title">
        <div>
          <h1>Benchmark Explorer</h1>
          <p>Historical Benchmark Results · Phase 6 hardening campaign</p>
        </div>
      </div>
      <Card className="console-panel">
        <div className="console-actions">
          <label>
            Workload{' '}
            <select
              value={workload}
              onChange={(event) => setSearch({ workload: event.target.value })}
            >
              {Object.keys(workloads).map((name) => (
                <option key={name}>{name}</option>
              ))}
            </select>
          </label>
          <label>
            Workers{' '}
            <select value={workers} onChange={(event) => setWorkers(event.target.value)}>
              <option value="all">All workers</option>
              <option value="1">One worker</option>
              <option value="2">Two workers</option>
            </select>
          </label>
          <label>
            Cache preparation{' '}
            <select value={warmth} onChange={(event) => setWarmth(event.target.value)}>
              <option value="all">Any preparation</option>
              <option value="warm">Prewarmed</option>
              <option value="cold">Cold</option>
            </select>
          </label>
        </div>
        <p>
          {workloads[workload]} Runs use k6, a deterministic fake provider, local Windows gateway
          workers, and Redis and PostgreSQL in Docker. Host contention and scheduled drops affect
          results. Timed metrics exclude warmups and generation prices are simulated.
        </p>
        <p>
          Each checkpoint is one k6 run. Compare matching workloads, worker counts, preparation and
          offered load. Client percentiles cover completed requests. Quota rejections are counted
          separately.
        </p>
        <div className="console-actions">
          {['burst', 'quota'].map((value) => (
            <button
              key={value}
              type="button"
              className="button"
              onClick={() => {
                setSearch({ workload: value })
                setWorkers('all')
                setWarmth('all')
                setSource('')
              }}
            >
              {value === 'burst' ? 'Single-flight bursts' : 'Quota rejection'}
            </button>
          ))}
        </div>
      </Card>
      <Card className="console-panel">
        <h2>Compare runs</h2>
        {runs.length > 0 ? (
          <>
            <p className="dashboard-note" id="benchmark-table-help">
              Scroll to see more runs and columns. Select a run to update the checkpoint below.
            </p>
            <div
              className="dashboard-table benchmark-table"
              tabIndex={0}
              role="region"
              aria-label="Benchmark comparison"
              aria-describedby="benchmark-table-help"
            >
              <table aria-label="Benchmark comparison">
                <thead>
                  <tr>
                    {[
                      'Run',
                      'Requests',
                      'Delivered req/s',
                      'Client P50 / P95 / P99 (ms)',
                      'Hit rate',
                      'Generation calls',
                      'Coalesced',
                      'Call reduction vs A',
                      'Unexpected errors',
                      'Drops',
                      'Estimated generation',
                      'Estimated savings vs A',
                    ].map((column) => (
                      <th scope="col" key={column}>
                        {column}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {runs.map((run) => (
                    <tr key={run.source}>
                      <th scope="row">
                        <button
                          type="button"
                          className="benchmark-selector text-accent underline text-left"
                          aria-pressed={selected?.source === run.source}
                          aria-controls="selected-checkpoint"
                          onClick={() => setSource(run.source)}
                        >
                          {run.variant} · {run.warm ? 'Warm' : 'Cold'} · {run.replicas}w · {run.vus}{' '}
                          VUs · rep {run.rep}
                        </button>
                      </th>
                      <td>{run.n}</td>
                      <td>{display(run.rps)}</td>
                      <td>
                        {[run.client_p50, run.client_p95, run.client_p99]
                          .map((value) => display(value))
                          .join(' / ')}
                      </td>
                      <td>{display(run.hit_pct, '%')}</td>
                      <td>{run.calls}</td>
                      <td>{run.coalesced}</td>
                      <td>{display(run.reduction_pct, '%')}</td>
                      <td>
                        {run.errors} ({display(run.n ? (100 * run.errors) / run.n : null, '%')})
                      </td>
                      <td>{run.dropped_iterations}</td>
                      <td>{money(run.gen_usd)}</td>
                      <td>{money(run.saved_usd)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        ) : (
          <p>No checkpoints match the selected filters.</p>
        )}
        <p>
          Variant A disables caching. B runs exact caching without coordination in the benchmark
          harness. C adds single-flight and D enables approved FAQ reuse. Hit rate divides exact and
          semantic hits by admitted cache-opted requests, including any degraded bypasses and
          coalesced followers. Quota rejections are tracked separately from unexpected errors. The
          reporter supplies savings only for matched, reconciled, fully delivered trials.
        </p>
      </Card>
      {selected && <RunDetails run={selected} />}
    </div>
  )
}

function RunDetails({ run }: { run: Run }) {
  return (
    <Card className="console-panel" id="selected-checkpoint">
      <h2>Selected checkpoint</h2>
      <p aria-live="polite">
        {variants[run.variant as keyof typeof variants]} ·{' '}
        <time dateTime={run.started}>{new Date(run.started).toLocaleString()}</time>
      </p>
      <p>
        {run.replicas} workers · {run.vus} VUs ·{' '}
        {run.workload === 'burst' || run.workload === 'quota'
          ? 'One request per concurrent VU'
          : run.rate + ' offered req/s for ' + run.seconds + ' s'}{' '}
        · {run.latency_ms} ms fake upstream delay · {run.warm_requests} prewarm requests ·{' '}
        {run.profile ? 'Profiling enabled' : 'Profiling disabled'}
      </p>
      <p>
        Exact {run.exact} · Semantic {run.semantic} · Miss {run.miss} · Bypass {run.bypass} ·
        Coalesced {run.coalesced} · Expected HTTP 429 {run.expected429}
      </p>
      <p>
        Mean cache lookup {display(run.lookup_mean_ms, ' ms')} · Generation call reduction vs A{' '}
        {display(run.reduction_pct, '%')} · Accounting {run.complete ? 'reconciled' : 'incomplete'}
      </p>
      <details className="chart-data break-all">
        <summary>Artifact provenance</summary>
        <p>
          <code>benchmarks/results/hardened/{run.source}</code>
        </p>
        <p>
          Protocol digest <code>{campaign.protocol}</code>
        </p>
        <p>
          Trace digest <code>{run.trace_sha256}</code>
        </p>
      </details>
    </Card>
  )
}
