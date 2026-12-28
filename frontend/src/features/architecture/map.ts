import {
  Activity,
  ArrowLeftRight,
  Boxes,
  Braces,
  BrainCircuit,
  CircleGauge,
  Cpu,
  Database,
  Fingerprint,
  KeyRound,
  Layers3,
  LockKeyhole,
  Merge,
  Network,
  Route,
  ScanSearch,
  ShieldCheck,
  SquareTerminal,
  Zap,
  type LucideIcon,
} from 'lucide-react'
import type { scenarios, Component } from './components'

type Node = [string, LucideIcon, 'api' | 'cache' | 'route' | 'data', string, string]
// Short labels keep the same system map readable at several zoom levels.
export const nodes: Record<Component, Node> = {
  client: [
    'Client',
    SquareTerminal,
    'api',
    'Send an OpenAI-compatible text request to POST /v1/chat/completions.',
    'HTTP clients can connect to any replica. A client retry after uncertain delivery can duplicate work.',
  ],
  gateway: [
    'FastAPI',
    Zap,
    'api',
    'Start a request deadline and reserve local capacity.',
    'Each process owns bounded pools and permits. Adding replicas also adds pressure on shared stores.',
  ],
  validation: [
    'Validation',
    Braces,
    'api',
    'Validate ordered messages, model and generation settings.',
    'The text-only schema limits parsing work and rejects incompatible features before generation.',
  ],
  auth: [
    'Identity',
    KeyRound,
    'api',
    'Resolve the bearer key to one tenant, role and policy.',
    'A fresh joined identity query makes revocations effective on the next authentication. Its cost scales with traffic.',
  ],
  registry: [
    'Model routing',
    Route,
    'api',
    'Resolve the alias and authorized primary before choosing a cache key.',
    'Each worker resolves its local registry. Route versions separate entries when a primary changes.',
  ],
  policy: [
    'Cache policy',
    ShieldCheck,
    'api',
    'Check the requested mode, tenant permission and deterministic settings.',
    'Opt-in reuse limits stale answers. Requests outside the eligible workload still require generation capacity.',
  ],
  limiter: [
    'Rate limiting',
    CircleGauge,
    'api',
    'Debit the tenant and key buckets together, even for a hit.',
    'One Lua decision coordinates replicas. A busy tenant concentrates traffic on shared Redis state.',
  ],
  fingerprint: [
    'Cache key',
    Fingerprint,
    'cache',
    'Hash the canonical request with identity, primary route and current generations.',
    'Separate keys reduce sharing across users but prevent responses crossing security boundaries.',
  ],
  exact: [
    'Redis exact',
    Layers3,
    'cache',
    'Check the scoped entry, expiry and generation in Redis.',
    'Shared data avoids per-process warmup. Expiry bounds freshness while a miss transfers load to generation.',
  ],
  semantic: [
    'FAQ policy',
    BrainCircuit,
    'cache',
    'Only a reviewed, single-turn FAQ can take this optional path.',
    'A closed catalog trades coverage for control. Changing the approved data requires a versioned policy.',
  ],
  embedding: [
    'Embeddings',
    Cpu,
    'cache',
    'Encode this question locally with the pinned MiniLM model.',
    'Every process needs inference memory. The CPU budget can become the bottleneck before generation.',
  ],
  search: [
    'Vector search',
    ScanSearch,
    'cache',
    'Find a scoped neighbor and check its exact record, score and safety signature.',
    'Flat search scans vectors. The reviewed FAQ corpus bounds the intended workload.',
  ],
  flight: [
    'Single-flight',
    Merge,
    'cache',
    'Coordinate identical misses by fingerprint, using local waiters and a shared lease.',
    'Local wakeups reduce polling. Followers still consume capacity and must finish within their deadlines.',
  ],
  lease: [
    'Lease',
    LockKeyhole,
    'cache',
    'Acquire a time-limited Redis lease with a unique owner token.',
    'An expiring owner enables recovery across replicas. Long pauses can let two generations overlap.',
  ],
  breaker: [
    'Circuit breaker',
    Activity,
    'route',
    'Check whether this route can accept an attempt or a recovery probe.',
    'Decisions are local to each process. A second worker can still call a route another worker has opened.',
  ],
  retry: [
    'Retry & failover',
    ArrowLeftRight,
    'route',
    'Classify the failed attempt and select an approved alternative within the remaining budget.',
    'Bounded attempts cap amplification. A fallback must have capacity and share the request deadline.',
  ],
  providers: [
    'Providers',
    Boxes,
    'route',
    'Dispatch through the selected adapter and validate the text response.',
    'Per-provider semaphores isolate capacity. The fake adapter isolates tests from vendor availability and cost.',
  ],
  accounting: [
    'PostgreSQL',
    Database,
    'data',
    'Record request summaries and individual generation or embedding attempts.',
    'A bounded queue and batched writes reduce database round trips. A full queue can lose records.',
  ],
  observability: [
    'Telemetry',
    Network,
    'data',
    'Measure activity with process counters and optionally sampled spans.',
    'Bounded metric labels control series count. Operators aggregate across processes separately.',
  ],
}

export const layout: Component[][] = [
  ['client', 'gateway', 'validation', 'auth', 'registry'],
  ['semantic', 'exact', 'fingerprint', 'limiter', 'policy'],
  ['embedding', 'search', 'flight', 'lease', 'breaker'],
  ['accounting', 'observability', 'retry', 'providers'],
]

export type Scenario = (typeof scenarios)[number]

export function describeStep(scenario: Scenario, index: number) {
  const { path, outcome } = scenario
  const id = path[index]!
  const next = path[index + 1]
  const last = path[index - 1]
  if (!next) return scenario.detail
  if (id === 'exact') {
    if (last === 'lease')
      return 'Recheck under ownership. An earlier leader could have published during election. Here the key is still cold.'
    return next === 'semantic'
      ? 'No exact entry matched. This request opted into approved FAQ reuse.'
      : 'The exact lookup missed. Check for another worker already generating this answer.'
  }
  if (id === 'limiter' && next === 'breaker')
    return 'Quota is available. Cache mode is off, so skip Redis cache lookup and coordination.'
  if (id === 'search')
    return 'The candidate failed a safety check. Refuse reuse and coordinate a fresh generation.'
  if (id === 'lease' && outcome === 'COALESCED')
    return 'Another worker owns the lease. Wait with bounded backoff and recheck for its published result.'
  if (id === 'providers' && next === 'retry')
    return 'The primary returned a retryable error. No completion was delivered.'
  if (id === 'breaker' && last === 'retry')
    return 'Check the fallback’s own circuit and available capacity.'
  if (id === 'providers' && next === 'exact')
    return 'The primary returned a complete response. Publish only if the owner and generations still match.'
  return nodes[id][3]
}
