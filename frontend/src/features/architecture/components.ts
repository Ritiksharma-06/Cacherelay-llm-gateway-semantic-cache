export const components = {
  client: [
    'Client',
    'React or HTTP client',
    'Bearer key, chat body and cache preference → HTTP request. The gateway returns a completion or an error unless the client disconnects.',
    'frontend/src/api/chat.ts',
    'Timeout or cancellation can occur before the response arrives.',
  ],
  gateway: [
    'FastAPI gateway',
    'FastAPI / asyncio',
    'OpenAI-compatible POST /v1/chat/completions → bounded handler → completion or sanitized error with safe headers.',
    'app/api/gateway.py',
    'Body and concurrency caps shed load. One request deadline bounds handling.',
  ],
  validation: [
    'Request validation',
    'Pydantic',
    'JSON, query string and cache mode → validated text-only request.',
    'app/api/schemas.py · app/api/gateway.py',
    'Malformed JSON and unsupported parameters return 400. Strict fields keep the request and cache identity aligned.',
  ],
  auth: [
    'Authentication',
    'PostgreSQL / SQLAlchemy',
    'Bearer token → tenant, key role and model/cache policy. The server derives the isolation boundary from this identity.',
    'app/db/identity.py',
    'Invalid or revoked keys fail closed. Policy is sourced from the database.',
  ],
  registry: [
    'Model routing',
    'Configured alias registry',
    'Alias, generation settings and tenant policy → ordered eligible provider routes.',
    'app/routing/registry.py · app/gateway/service.py',
    'Unknown or unauthorized routes are rejected. Resolution before cache access binds entries to the configured primary.',
  ],
  policy: [
    'Cache eligibility',
    'Tenant cache policy and request settings',
    'Requested cache mode, tenant entitlement and generation settings → cache eligibility or permission error.',
    'app/cache/identity.py · app/gateway/service.py',
    'Missing cache entitlement returns 403 before rate limiting. Nondeterministic requests bypass reuse.',
  ],
  limiter: [
    'Rate limiting',
    'Redis Lua',
    'Authenticated identity → tenant and key admission decision.',
    'app/coordination/limiter.py',
    'Exhausted quota returns 429. A shared atomic check coordinates gateway replicas. Redis admission failures reject the request.',
  ],
  fingerprint: [
    'Request fingerprinting',
    'Canonical JSON / Redis epochs',
    'Validated request, policy scope, primary route and epoch snapshot → exact key and lease key.',
    'app/cache/identity.py',
    'Epoch changes fence stale writes. Including the key identity limits reuse to the same authenticated scope.',
  ],
  exact: [
    'Exact cache',
    'Redis',
    'Fingerprint and epochs → validated completion or miss. Eligible primary results can be published with TTL.',
    'app/cache/exact.py · app/coordination/singleflight.py',
    'Expiry and invalidation reduce reuse. Coordination degradation can bypass cache or fail within the request budget.',
  ],
  semantic: [
    'Semantic cache',
    'Approved FAQ catalog',
    'Single-turn request and versioned scope → eligible FAQ text for the optional semantic path.',
    'app/cache/faq.py · app/cache/semantic.py · app/embeddings/__init__.py',
    'Unavailable embeddings or rejected candidates fall through. The approved catalog and signature checks limit false reuse and coverage.',
  ],
  embedding: [
    'Embedding generation',
    'MiniLM · local CPU',
    'Approved FAQ text → normalized 384-dimensional vector.',
    'app/embeddings/__init__.py · app/cache/semantic.py',
    'A bounded worker protects the event loop. Timeout or saturation sacrifices a potential hit.',
  ],
  search: [
    'Similarity search',
    'Redis Search · FLAT cosine',
    'Query vector and scope → nearest candidate, then a revalidated exact response or a miss.',
    'app/cache/semantic.py · app/cache/faq.py',
    'A 0.94 cosine threshold and signature checks reject risky matches. Search failure falls through to coordination.',
  ],
  flight: [
    'Single-flight coordination',
    'Redis leases / asyncio',
    'Scoped cache miss → elected leader or bounded follower wait for a published result.',
    'app/coordination/singleflight.py',
    'Lease loss or invalidation fences publication. Followers recheck and can receive a coalesced result.',
  ],
  breaker: [
    'Circuit breaker',
    'Per-process, per-route state',
    'Candidate and attempt outcome → admission, skip or half-open probe.',
    'app/routing/breaker.py · app/routing/router.py',
    'Open circuits skip attempts. Per-process state protects local capacity and can differ between replicas.',
  ],
  lease: [
    'Distributed lease',
    'Redis · token ownership',
    'Fingerprint and unique token → temporary lease. The owner rechecks the cache before dispatch.',
    'app/cache/exact.py · app/coordination/singleflight.py',
    'Expiry lets another worker take over. Only the matching owner can release its lease. Duplicate generation remains possible.',
  ],
  retry: [
    'Retry and failover',
    'Async provider router',
    'Candidate availability and classified provider failure → next authorized route, bounded retry or terminal error.',
    'app/routing/router.py',
    'Retryable failures prefer fallback. Retry backoff, provider capacity and attempt count share the request deadline.',
  ],
  providers: [
    'Provider adapters',
    'Deterministic fake / HTTPX adapters',
    'Text generation settings → normalized completion, usage or classified failure.',
    'app/providers/fake.py · app/providers/openai.py · app/providers/ollama.py',
    'Upstream timeouts or invalid payloads fail safely. Normalized text responses constrain the supported API.',
  ],
  accounting: [
    'Accounting',
    'PostgreSQL / async writer',
    'Authenticated request and captured attempts → tenant-scoped usage rows.',
    'app/usage/events.py · app/usage/store.py · app/usage/report.py',
    'Bounded best-effort recording can lag or drop under pressure. Writes stay off the response path.',
  ],
  observability: [
    'Observability',
    'Prometheus / Grafana / OpenTelemetry',
    'Gateway events and optional sampled spans → operator metrics, dashboards and traces.',
    'app/telemetry.py · app/tracing.py · docker/grafana/dashboards/cacherelay.json',
    'Sampling and exporter health affect coverage. The console has no authorized stage trace feed.',
  ],
} as const

export type Component = keyof typeof components
const admitted = [
  'client',
  'gateway',
  'validation',
  'auth',
  'registry',
  'policy',
  'limiter',
] as const
const cache = [...admitted, 'fingerprint', 'exact'] as const
const semantic = [...cache, 'semantic', 'embedding', 'search'] as const
const leader = ['flight', 'lease', 'exact', 'breaker', 'providers', 'exact'] as const

export const scenarios: {
  name: string
  path: readonly Component[]
  detail: string
  outcome: string
}[] = [
  {
    name: 'Exact cache hit',
    outcome: 'EXACT_HIT',
    path: cache,
    detail:
      'An eligible request returns a validated exact entry before semantic lookup or generation.',
  },
  {
    name: 'Semantic cache hit',
    outcome: 'SEMANTIC_HIT',
    path: semantic,
    detail:
      'An exact miss checks the approved FAQ workload. A validated semantic match avoids generation and can still incur an embedding attempt.',
  },
  {
    name: 'Exact cache miss',
    outcome: 'MISS',
    path: [...cache, ...leader],
    detail:
      'The exact-mode leader generates and publishes an eligible primary result. Semantic mode may also check vector candidates first.',
  },
  {
    name: 'Semantic cache rejection',
    outcome: 'MISS',
    path: [...semantic, ...leader],
    detail:
      'A candidate fails the similarity or signature check. The leader generates a fresh answer to avoid unsafe reuse.',
  },
  {
    name: 'Cache bypass',
    outcome: 'BYPASS',
    path: [...admitted, 'breaker', 'providers'],
    detail:
      'With cache mode off, an admitted request proceeds to provider routing without fingerprinting or lookup.',
  },
  {
    name: 'Single-flight request coalescing',
    outcome: 'COALESCED',
    path: [...cache, 'flight', 'lease', 'exact'],
    detail:
      'A follower waits on a matching lease, then reads the result published by the leader. Arrival time can yield an ordinary exact hit instead.',
  },
  {
    name: 'Rate-limit rejection',
    outcome: 'HTTP 429',
    path: admitted,
    detail:
      'Redis admission rejects an over-quota request with HTTP 429 before cache or provider work.',
  },
  {
    name: 'Provider failover',
    outcome: 'BYPASS',
    path: [...admitted, 'breaker', 'providers', 'retry', 'breaker', 'providers'],
    detail:
      'An authorized fallback returns the completion within the original deadline. Cache mode is off. If every route fails, the gateway returns an error.',
  },
]
