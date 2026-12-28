import { Link } from 'react-router-dom'
import {
  Activity,
  BrainCircuit,
  ChevronDown,
  Database,
  Layers,
  ShieldCheck,
  Zap,
} from 'lucide-react'

const topics = [
  {
    name: 'Backend engineering',
    icon: Zap,
    question: 'What keeps a slow provider from blocking the gateway?',
    implementation:
      'FastAPI exposes an OpenAI-compatible subset of REST endpoints. Pydantic validates text messages and generation settings. The application lifespan creates shared pools and injects dependencies into the gateway. Async Python awaits I/O through typed provider adapters for fake, OpenAI and Ollama models.',
    decision:
      'Per-call clients would simplify ownership but pay repeated setup costs. Shared HTTP pools with bounded permits reuse connections. An overall deadline limits waits across stages.',
    limit:
      'Unknown fields and unsupported streaming fail validation. A full process can reject new work. Cancellation releases local resources but cannot recall an upstream request already delivered.',
    evidence: 'Gateway tests cover malformed requests, deadline expiry and disconnects.',
    files: [
      'app/api/gateway.py',
      'app/api/schemas.py',
      'app/core/lifespan.py',
      'app/gateway/service.py',
      'app/providers/base.py',
      'tests/unit/test_gateway.py',
    ],
  },
  {
    name: 'Distributed systems',
    icon: Layers,
    question: 'How can two workers share one cold generation?',
    implementation:
      'Single-flight elects a leader for a fingerprint. An expiring Redis lease carries a unique owner token. The leader checks again after election. Local followers can wait on an asyncio event. Remote followers poll with jitter and a deadline.',
    decision:
      'A process lock can only collapse requests within one worker. Atomic Redis Lua scripts check ownership and generations at publication. Cleanup compares the owner token so a cancelled leader cannot delete a successor’s lease.',
    limit:
      'Waiters consume capacity. A stalled worker can outlive its lease, and a failed publish can force a second generation. These bounds prevent indefinite waiting but leave duplicate execution possible.',
    evidence:
      'The healthy 100-client cold burst in the coordinated Phase 6 runs recorded one generation. The harness also exercised two independent gateway processes sharing Redis and PostgreSQL.',
    files: [
      'app/coordination/singleflight.py',
      'app/cache/exact.py',
      'tests/integration/test_exact.py',
      'tests/e2e/test_gateway_e2e.py',
      'docs/BENCHMARKS.md',
    ],
  },
  {
    name: 'Caching architecture',
    icon: Database,
    question: 'When is a cached answer still valid?',
    implementation:
      'A SHA-256 fingerprint of canonical JSON binds ordered messages, settings, primary route, tenant, key, role, policy and generations. Redis holds validated exact responses with bounded TTL. An authorized invalidation rotates the tenant or model generation.',
    decision:
      'Shared Redis enables reuse across workers. A process-local cache would need its own invalidation channel. Exact lookup comes first because it can skip model inference and vector search entirely.',
    limit:
      'A late writer with stale generations is fenced. Old entries occupy memory until expiry. Redis rollback can undo invalidation. Requests with caching disabled still pass admission.',
    evidence:
      'Identity fixtures vary parameters and scope. Integration cases exercise expiry, rotation during lookup and stale publication.',
    files: [
      'app/cache/identity.py',
      'app/cache/exact.py',
      'tests/unit/test_cache_identity.py',
      'tests/integration/test_exact.py',
    ],
  },
  {
    name: 'AI engineering',
    icon: BrainCircuit,
    question: 'Can a close paraphrase change the correct answer?',
    implementation:
      'After an exact miss, eligible single-turn FAQ questions use a pinned local MiniLM encoder. Redis FLAT search finds a scoped neighbor. The gateway recomputes cosine similarity on 384-dimensional vectors, checks the 0.94 threshold, applies the FAQ signature guard and validates the underlying exact record.',
    decision:
      'A lower threshold could cover more paraphrases but risks reusing a wrong answer. The reviewed workload limits reuse to approved questions. Generation remains available through the normal provider path.',
    limit:
      'If embedding or search fails, the request can continue as a miss. A high score cannot certify factual equivalence. New domains need their own labeled release gate.',
    evidence:
      'Held-out evaluation accepted 43 of 192 equivalent pairs and 0 of 368 negatives. These results apply to the reviewed FAQ set.',
    files: [
      'app/cache/faq.py',
      'app/cache/semantic.py',
      'app/embeddings/__init__.py',
      'docs/SEMANTIC_EVALUATION.md',
    ],
  },
  {
    name: 'Reliability and security',
    icon: ShieldCheck,
    question: 'Which errors are safe to retry?',
    implementation:
      'PostgreSQL resolves each key and policy. Redis atomically checks both rate limits. An alias resolves to authorized routes. Per-process circuit breakers skip unhealthy destinations. Retryable failures can select a compatible fallback within the remaining budget.',
    decision:
      'Unlimited retries amplify overload. The router shares one attempt budget across routes, limits concurrency per provider and avoids retries on ambiguous delivery. A fallback response cannot populate the primary cache.',
    limit:
      'Quota exhaustion returns 429. Redis admission failure blocks work even when cache reads could degrade. Breakers vary by worker. Adding replicas increases aggregate provider and database demand.',
    evidence:
      'Router and admission fixtures exercise half-open probes, retry limits, shared buckets and dependency outages.',
    files: [
      'app/db/identity.py',
      'app/coordination/limiter.py',
      'app/routing/router.py',
      'app/routing/breaker.py',
      'tests/unit/test_routing.py',
      'tests/integration/test_limiter.py',
    ],
  },
  {
    name: 'Data and observability',
    icon: Activity,
    question: 'How much generation did a cached response actually cost?',
    implementation:
      'PostgreSQL stores tenant request summaries and separate generation and embedding attempts. Attempt tokens and price versions support estimates. A cached response can repeat earlier token metadata without incurring another generation. Prometheus records process metrics, Grafana presents dashboards and OpenTelemetry provides optional sampled spans.',
    decision:
      'A relational transaction groups a request and its attempts. Batched asynchronous writes avoid putting a database commit on every response path. In-memory counters alone cannot support per-request reconciliation.',
    limit:
      'A full queue can lose events. Unknown prices stay unavailable. Operator metrics lack tenant scope. Production deployment would need store redundancy, durability testing and capacity validation.',
    evidence:
      'The hardened benchmark reconciles per-run counters with stored records after drain. Scheduled drops and latency misses are reported separately from HTTP errors.',
    files: [
      'app/usage/events.py',
      'app/usage/store.py',
      'app/usage/report.py',
      'app/telemetry.py',
      'app/tracing.py',
      'benchmarks/verify.py',
      'docs/BENCHMARKS.md',
    ],
  },
]

export function Engineering() {
  return (
    <section className="console-stack engineering">
      <h2>Engineering Deep Dive</h2>
      {topics.map(
        ({ name, icon: Icon, question, implementation, decision, limit, evidence, files }) => (
          <details className="card" key={name}>
            <summary>
              <Icon />
              <span>
                {name}
                <strong>{question}</strong>
              </span>
              <ChevronDown size={18} />
            </summary>
            <dl>
              {[
                ['Implementation', implementation],
                ['Design decision', decision],
                ['Failure modes and limits', limit],
                ['Verification', evidence],
              ].map(([label, value]) => (
                <div key={label}>
                  <dt>{label}</dt>
                  <dd>{value}</dd>
                </div>
              ))}
            </dl>
            <div className="source-files">
              {files.map((file) => (
                <code key={file}>{file}</code>
              ))}
            </div>
          </details>
        ),
      )}
      <Link className="button" to="/benchmarks?workload=burst">
        Inspect the historical concurrency results
      </Link>
    </section>
  )
}
