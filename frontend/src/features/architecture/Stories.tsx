import { useState } from 'react'
import { ArrowRight, ArrowLeft, Check, RotateCcw } from 'lucide-react'
import { Button } from '../../components/ui'

const stories = [
  {
    title: 'Stampede vs single-flight',
    lanes: [
      ['Without coordination', 'Three misses', 'Three calls', 'Three answers'],
      ['Leader A', 'Cold key', 'Acquire lease', 'Publish once'],
      ['Follower B', 'Same key', 'Wait', 'Read result'],
      ['Follower C', 'Same key', 'Wait', 'Read result'],
    ],
    steps: [
      'Three identical requests arrive before a cold answer is available. A simple cache-aside implementation lets every caller start generation.',
      'With single-flight enabled, one owner rechecks the cache and generates. Followers wait within their deadlines.',
      'In this healthy example one generation serves all three. A lost lease or failed publication can allow duplicate work.',
    ],
  },
  {
    title: 'Exact vs semantic',
    lanes: [
      ['Identical text', 'Exact hit', 'Skip embedding', 'Reuse answer'],
      ['FAQ paraphrase', 'Exact miss', 'Embed + search', 'Guard accepts'],
      ['Unsafe neighbor', 'Exact miss', 'Embed + search', 'Guard rejects'],
    ],
    steps: [
      'Exact identity includes ordered text and settings. Even a small wording change can yield a different key.',
      'Only an eligible, approved FAQ proceeds to local embedding and scoped vector search.',
      'A close score alone is insufficient. Revalidate the seed, expiry and signature before reusing a response.',
    ],
  },
  {
    title: 'Provider failover',
    lanes: [
      ['Primary', 'Circuit admits', 'Retryable error', 'Stop primary'],
      ['Fallback', 'Authorized', 'Check budget', 'Generate'],
      ['Cache', 'Primary key', 'No result', 'Skip write'],
    ],
    steps: [
      'Resolve the configured primary and compatible authorized alternatives.',
      'An eligible failure can move to a fallback. Ambiguous delivery stops the chain.',
      'Report the actual provider. Keep its result out of the primary cache.',
    ],
  },
  {
    title: 'Tenant isolation',
    lanes: [
      ['Tenant A', 'Same prompt', 'Scope A', 'Exact hit'],
      ['Tenant B', 'Same prompt', 'Scope B', 'Own lookup'],
    ],
    steps: [
      'Two clients ask the same question. The server resolves the bearer credentials independently.',
      'Tenant, key, role and policy enter the fingerprint before any lookup.',
      'B cannot consume A’s entry or join A’s lease. Scoped accounting keeps their attempts separate.',
    ],
  },
  {
    title: 'TTL and invalidation',
    lanes: [
      ['Natural expiry', 'Publish', 'TTL elapses', 'Miss'],
      ['Admin rotation', 'Generation A', 'Rotate to B', 'A unreachable'],
      ['Late writer', 'Snapshot A', 'Still working', 'Write fenced'],
    ],
    steps: [
      'A tenant policy caps the lifetime of an eligible entry. A leader captures the current generations.',
      'Expiry removes access over time. An authorized invalidation changes the namespace immediately for fresh snapshots.',
      'The stale writer cannot publish into B. Old records age out. Redis rollback remains a durability limit.',
    ],
  },
  {
    title: 'Gateway replication',
    lanes: [
      ['Harness', 'Split trace', 'Worker A', 'Local pools'],
      ['Harness', 'Split trace', 'Worker B', 'Local pools'],
      ['Shared state', 'One tenant', 'Redis leases', 'PostgreSQL'],
    ],
    steps: [
      'Compose runs a single gateway. The verified two-worker harness alternates k6 destinations directly.',
      'Each worker owns its own semaphores, circuits and queues. Shared identity and coordination keep cross-worker requests consistent within store guarantees.',
      'A production load balancer and redundant stores are future deployment options. Pool pressure grows with replica count.',
    ],
  },
  {
    title: 'Accounting and signals',
    lanes: [
      ['Request', 'Chat', 'Primary call', 'Response'],
      ['Accounting', 'Identify', 'Record attempt', 'Queue bundle'],
      ['Telemetry', 'Request ID', 'Metrics + span', 'Operator view'],
    ],
    steps: [
      'The gateway assigns a request ID and associates authenticated work with its tenant.',
      'Attempt usage belongs to the upstream call. A cached reply can carry historical tokens without a fresh call.',
      'A bounded writer persists queued events asynchronously. Metrics and optional sampled traces have different coverage from tenant accounting.',
    ],
  },
]

export function Stories() {
  const [index, choose] = useState(0)
  const [step, seek] = useState(0)
  const story = stories[index]!
  return (
    <section className="card console-panel story">
      <div className="dashboard-heading">
        <h2>Conceptual Simulation</h2>
        <select
          aria-label="Distributed systems example"
          value={index}
          onChange={(event) => {
            choose(Number(event.target.value))
            seek(0)
          }}
        >
          {stories.map(({ title }, i) => (
            <option key={title} value={i}>
              {title}
            </option>
          ))}
        </select>
      </div>
      <div className="lanes">
        {story.lanes.map(([name, ...stages], i) => (
          <div key={i} className="lane">
            <strong>{name}</strong>
            {stages.map((label, j) => (
              <span key={j} aria-current={j === step ? 'step' : undefined}>
                {j < step ? <Check size={14} /> : j === step ? <ArrowRight size={14} /> : null}
                {label}
              </span>
            ))}
          </div>
        ))}
      </div>
      <div className="dashboard-heading">
        <Button disabled={step === 0} onClick={() => seek(step - 1)}>
          <ArrowLeft size={16} />
          Back
        </Button>
        <span>Step {step + 1} of 3</span>
        {step === 2 ? (
          <Button onClick={() => seek(0)}>
            <RotateCcw size={16} />
            Replay
          </Button>
        ) : (
          <Button className="play-button" onClick={() => seek(step + 1)}>
            Next
            <ArrowRight size={16} />
          </Button>
        )}
      </div>
      <p role="status">{story.steps[step]}</p>
    </section>
  )
}
