import { Link } from 'react-router-dom'
import {
  ArrowRight,
  Workflow,
  KeyRound,
  MessagesSquare,
  Boxes,
  Layers3,
  Database,
  Bot,
  ArrowUpRight,
  Headphones,
  Library,
  Terminal,
  Network,
  Route,
} from 'lucide-react'

const journey = [
  ['Connect to the gateway', 'Provision a development key and connect a local tenant.', '/docs'],
  ['Send your first request', 'Try the sample chat request in the Playground.', '/playground'],
  [
    'Experience caching',
    'Enable exact caching in Playground, send twice and compare outcomes and latency in Inspector.',
    '/inspector',
  ],
  [
    'Explore the architecture',
    'Follow Redis lookups, semantic checks and provider routing.',
    '/architecture',
  ],
  [
    'Run a guided demonstration',
    'Step through concurrent requests sharing one generation.',
    '/demo',
  ],
  ['Analyze the results', 'Compare measured workloads in Benchmark Explorer.', '/benchmarks'],
] as const

const publicJourney = [
  ['Follow a request', 'Step through cache lookups and provider routing.', '/architecture'],
  [
    'Explore engineering decisions',
    'See the trade-offs behind cache identity, quotas, and single-flight.',
    '/architecture?view=engineering',
  ],
  ['Try a simulation', 'Step through concurrent requests sharing one generation.', '/demo'],
  ['Compare historical results', 'Filter measured workloads in Benchmark Explorer.', '/benchmarks'],
] as const

const applications = [
  [
    Headphones,
    'AI customer support',
    'Repeated support questions can trigger the same expensive generation. Opt into exact caching for stable instructions and bypass reuse for personal account details.',
  ],
  [
    Library,
    'Enterprise FAQ assistants',
    'Approved paraphrases can reuse a reviewed answer through scoped vector search. Changed policies require invalidation and a reviewed catalog.',
  ],
  [
    Terminal,
    'Developer AI platforms',
    'One compatible API can enforce tenant quotas and track model attempts across tools. Usage estimates depend on reported tokens and configured prices.',
  ],
  [
    Network,
    'High-traffic applications',
    'Simultaneous cold requests can overwhelm a provider. A shared lease lets identical callers wait for one answer while the leader stays healthy.',
  ],
  [
    Route,
    'Multi-provider infrastructure',
    'A failing primary can stall requests. Circuit breakers and approved fallback routes limit repeated work. Ambiguous delivery can still end the request.',
  ],
] as const

function Comparison({ relay }: { relay: boolean }) {
  const steps = relay
    ? ([
        [MessagesSquare, 'Requests'],
        [Boxes, 'Gateway'],
        [Layers3, 'Redis'],
        [Bot, 'One call'],
      ] as const)
    : ([
        [MessagesSquare, 'Requests'],
        [Bot, 'Provider'],
        [Database, 'Three calls'],
      ] as const)
  return (
    <section className="card comparison" data-relay={relay}>
      <h3>{relay ? 'With CacheRelay' : 'Direct to provider'}</h3>
      <ol>
        {steps.map(([Icon, label], index) => (
          <li key={label}>
            {index > 0 && <ArrowRight size={15} />}
            <Icon size={23} />
            {label}
          </li>
        ))}
      </ol>
      <p>
        {relay
          ? 'One leader generates. Two followers reuse the published answer if the lease and write succeed.'
          : 'Three overlapping copies of the same request can each trigger generation, adding latency and provider cost.'}
      </p>
    </section>
  )
}

export function Introduction() {
  const publicShowcase = import.meta.env.MODE === 'public'
  return (
    <div className="intro">
      <section className="card intro-hero">
        <h1>Overview</h1>
        <h2>One gateway for repeated LLM requests</h2>
        <p>
          CacheRelay sits between applications and model providers. It serves eligible answers from
          Redis, recognizes approved FAQ paraphrases and combines identical requests arriving
          together.
        </p>
        <div className="console-actions">
          <Link className="button primary-action" to="/architecture">
            <Workflow size={17} />
            Explore Architecture
          </Link>
          <Link className="button" to="/?live=1">
            <KeyRound size={16} />
            Connect to Gateway
          </Link>
          <a
            className="button"
            href="https://github.com/Ritiksharma-06/Cacherelay-llm-gateway-semantic-cache"
          >
            View source on GitHub
          </a>
        </div>
        <p className="dashboard-note">
          Explore diagrams and historical results offline. Live requests and tenant data require a
          gateway key.
        </p>
      </section>
      <section>
        <h2>Three requests for the same answer</h2>
        <p>Illustrative example · a cold cache and identical, eligible requests</p>
        <div className="comparison-grid">
          <Comparison relay={false} />
          <Comparison relay />
        </div>
        <p>
          Fewer generation calls can lower estimated spend. Warm hits can also cut latency. Shared
          quotas, circuit breakers, accounting and telemetry give teams a single place to control
          traffic and investigate failures.
        </p>
      </section>
      <section>
        <h2>Get started with CacheRelay</h2>
        <ol className="journey">
          {(publicShowcase ? publicJourney : journey).map(([title, detail, path], i) => (
            <li key={title}>
              <Link to={path}>
                <span>{i + 1}</span>
                <div>
                  <h3>{title}</h3>
                  <p>{detail}</p>
                </div>
                <ArrowUpRight size={16} />
              </Link>
            </li>
          ))}
        </ol>
        {publicShowcase ? (
          <p>
            The public showcase runs without a gateway. Read the{' '}
            <Link className="text-accent underline" to="/docs">
              live console setup guide
            </Link>{' '}
            to connect with a gateway you operate.
          </p>
        ) : (
          <p>
            For live results, connect a tenant admin key to view{' '}
            <Link className="text-accent underline" to="/cache">
              Cache Analytics
            </Link>{' '}
            and{' '}
            <Link className="text-accent underline" to="/usage">
              Usage &amp; Cost
            </Link>
            .
          </p>
        )}
      </section>
      <section>
        <h2>Where this design fits</h2>
        {applications.map(([Icon, title, detail]) => (
          <details key={title} className="application">
            <summary>
              <Icon size={18} />
              {title}
            </summary>
            <p>{detail}</p>
          </details>
        ))}
      </section>
    </div>
  )
}
