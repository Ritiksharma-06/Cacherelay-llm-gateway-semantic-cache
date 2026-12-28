import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { ConnectKey, hasOnlyFakeAlias, useWorkspace, type Session } from '../../app/session'
import { getModels } from '../../api/chat'
import { Button, Card } from '../../components/ui'
import { display } from '../overview/DashboardCharts'
import { demoJobs, matchesScenario, type LiveScenario } from './scenarios'
import { Stories } from '../architecture/Stories'
import '../architecture/explorer.css'

const scenarios = {
  exact: {
    title: 'Exact cache miss and hit',
    configuration: 'Two serial calls with one fresh prompt.',
    expected: 'One MISS followed by one EXACT_HIT.',
    components:
      'Cache-aside looks up a tenant-scoped key in Redis. The successful miss publishes a response for the repeat.',
  },
  semantic: {
    title: 'Semantic similarity',
    configuration:
      'Two serial approved backup questions. Use a fresh FAQ-approved tenant with local embeddings enabled.',
    expected:
      'One MISS followed by one SEMANTIC_HIT. Previously warmed prompts can return exact hits.',
    components:
      'The FAQ allowlist, local encoder and Redis vector search check similarity inside the tenant and the approved intent.',
  },
  concurrent: {
    title: 'Single-flight',
    configuration:
      'Three concurrent identical calls with a fresh prompt. A delayed fake provider makes overlap observable.',
    expected:
      'One MISS plus two COALESCED responses when requests overlap. Late arrivals can return EXACT_HIT.',
    components:
      'A Redis lease elects an owner. Followers wait for an eligible publication under their own deadline.',
  },
  bypass: {
    title: 'Cached versus uncached latency',
    configuration: 'Three serial calls. Cache off, cold exact, warm exact.',
    expected: 'BYPASS, MISS and EXACT_HIT. Compare browser elapsed milliseconds for this run.',
    components:
      'Bypass dispatches generation. A warm exact hit avoids dispatch. Three observations illustrate a request path and do not establish a speedup.',
  },
} satisfies Record<
  LiveScenario,
  { title: string; configuration: string; expected: string; components: string }
>

const enabled = import.meta.env.DEV && import.meta.env.VITE_ENABLE_LOCAL_DEMOS === '1'

export function DemoLab() {
  const { session, disconnect } = useWorkspace()
  return (
    <div className="console-stack">
      <div className="page-title">
        <div>
          <h1>Demo Lab</h1>
          <p>Guided experiments with deterministic requests and historical reliability evidence.</p>
        </div>
        {session && enabled && <Button onClick={disconnect}>Disconnect key</Button>}
      </div>
      <Stories />
      {enabled ? (
        session ? (
          <Experiments key={session.id} session={session} />
        ) : (
          <ConnectKey />
        )
      ) : (
        <Card className="console-panel">
          <h2>Local experiments</h2>
          <p>
            Live controls require the local development console with{' '}
            <code>VITE_ENABLE_LOCAL_DEMOS=1</code>, a disposable tenant and a gateway configured
            solely with the deterministic fake provider.
          </p>
          <ul>
            {Object.values(scenarios).map(({ title, expected }) => (
              <li key={title}>
                <strong>{title}</strong> · {expected}
              </li>
            ))}
          </ul>
        </Card>
      )}
      <Card className="console-panel">
        <h2>Rate limiting · historical demonstration</h2>
        <p>
          Objective: verify quota enforcement across workers. The hardened quota checkpoint ran 12
          concurrent calls against a shared Redis bucket with two admissions. Expected and observed:
          two admitted, ten HTTP 429, and zero unexpected errors.
        </p>
        <Link className="text-accent underline" to="/benchmarks?workload=quota">
          Inspect historical quota checkpoints
        </Link>
      </Card>
      <Card className="console-panel">
        <h2>Provider failover · conceptual demonstration</h2>
        <p>
          Objective: follow a recoverable primary failure. The router checks retry and fallback
          rules and consults worker-local breakers before dispatch. Expect a usable fallback only
          when the failure is eligible and an authorized fallback is available inside the remaining
          deadline. See the architecture example for the path.
        </p>
        <Link className="text-accent underline" to="/architecture">
          Explore the routing path
        </Link>
      </Card>
    </div>
  )
}

function Experiments({ session }: { session: Session }) {
  const { busy, cancel, execute, runs } = useWorkspace()
  const [active, setActive] = useState<{ kind: LiveScenario; id: string; count: number }>()
  const [notice, setNotice] = useState<string>()
  const models = useQuery({
    queryKey: ['models', session.id],
    queryFn: ({ signal }) => getModels(session.token, signal),
  })
  const ready = !models.isFetching && !models.isError && hasOnlyFakeAlias(models.data)
  const results = runs.filter(({ submission }) => active && submission.experiment === active.id)
  const outcomes = results.map(({ response, failure }) =>
    response?.error
      ? 'HTTP ' + response.status
      : (response?.headers['x-cache-status'] ?? failure ?? 'Unavailable'),
  )
  const counts = [...new Set(outcomes)].map(
    (outcome) => outcomes.filter((value) => value === outcome).length + ' ' + outcome,
  )
  return (
    <>
      <Card className="console-panel">
        <p>
          Local fake-only gateway and disposable tenant required. Each run sends at most three
          requests with a 15-second total browser budget. Start is explicit and cancellation stops
          browser requests. Gateway work may already have finished.
        </p>
        {models.isPending && <p role="status">Checking the fake-chat alias…</p>}
        {!models.isPending && !ready && (
          <p role="status">Connect a key authorized only for fake-chat.</p>
        )}
        <Button
          className="self-start"
          disabled={models.isFetching || busy}
          onClick={() => void models.refetch()}
        >
          Refresh aliases
        </Button>
      </Card>
      <div className="dashboard-charts">
        {(Object.keys(scenarios) as LiveScenario[]).map((kind) => {
          const scenario = scenarios[kind]
          return (
            <Card key={kind} className="console-panel">
              <h2>{scenario.title}</h2>
              <p>{scenario.configuration}</p>
              <p>{scenario.expected}</p>
              <p>{scenario.components}</p>
              <Button
                className="self-start"
                disabled={busy || !ready}
                onClick={() => {
                  const id = crypto.randomUUID()
                  const jobs = demoJobs(kind).map((job) => ({ ...job, experiment: id }))
                  setActive({ kind, id, count: jobs.length })
                  setNotice(undefined)
                  void execute(jobs, kind === 'concurrent', 15_000).then(setNotice)
                }}
              >
                Start {scenario.title.toLowerCase()}
              </Button>
            </Card>
          )
        })}
      </div>
      {(active || busy) && (
        <Card className="console-panel">
          <h2>{active ? scenarios[active.kind].title + ' results' : 'Active console request'}</h2>
          {notice && <p role="alert">{notice}</p>}
          {active && (
            <p role="status">
              {results.length} of {active.count} responses resolved. {counts.join(' · ')}
              {busy
                ? ' · Running'
                : matchesScenario(active.kind, outcomes)
                  ? ' · Expected sequence observed'
                  : ' · Expected sequence not observed'}
            </p>
          )}
          {busy && (
            <Button className="self-start" onClick={cancel}>
              Cancel active run
            </Button>
          )}
          {results.length > 0 && (
            <ul>
              {results.map((run, i) => (
                <li key={run.id}>
                  {run.submission.label} · {outcomes[i]} ·{' '}
                  {display(run.elapsed, ' ms browser time')}
                </li>
              ))}
            </ul>
          )}
          {results.length > 0 && (
            <Link className="text-accent underline" to="/inspector">
              Inspect request details
            </Link>
          )}
        </Card>
      )}
    </>
  )
}
