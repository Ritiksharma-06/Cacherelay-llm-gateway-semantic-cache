import { useQuery } from '@tanstack/react-query'
import { Activity, Database, Layers, RefreshCw, Server, type LucideIcon } from 'lucide-react'
import { health } from '../../api/health'
import { GatewayError } from '../../api/client'
import { Button, Card } from '../../components/ui'

function CheckRow({
  icon: Icon,
  name,
  value,
}: {
  icon: LucideIcon
  name: string
  value: 'alive' | 'up' | 'down' | 'checking' | undefined
}) {
  return (
    <div className="check">
      <Icon size={18} aria-hidden="true" />
      <span>{name}</span>
      <strong data-state={value} className="indicator">
        {value ?? 'Unknown'}
      </strong>
    </div>
  )
}

function failureMessage(error: Error) {
  if (error instanceof GatewayError && error.reason === 'timeout')
    return 'A health check timed out. Refresh to try again.'
  if (error instanceof GatewayError && error.reason === 'invalid')
    return 'The gateway returned an unexpected health response.'
  return 'Could not complete the health checks. Check the gateway connection and refresh.'
}

export function GatewayHealth() {
  const live = useQuery({
    queryKey: ['health', 'live'],
    queryFn: ({ signal }) => health.live(signal),
  })
  const ready = useQuery({
    queryKey: ['health', 'ready'],
    queryFn: ({ signal }) => health.ready(signal),
  })
  const busy = live.isFetching || ready.isFetching
  const error = ready.error ?? live.error
  const checks = ready.isSuccess ? ready.data.checks : undefined
  const state = busy
    ? 'checking'
    : ready.isSuccess && ready.data.status === 'not_ready'
      ? 'down'
      : error
        ? 'unknown'
        : 'up'
  const titles = {
    checking: 'Checking gateway',
    down: 'Not ready',
    unknown: 'Health unavailable',
    up: 'Ready',
  }
  const detail = busy
    ? 'Checking the gateway and its dependencies…'
    : state === 'down'
      ? 'One or more dependencies failed the readiness check.'
      : error
        ? failureMessage(error)
        : 'The gateway is responding and both dependencies are up.'
  const checked = Math.max(
    live.dataUpdatedAt,
    ready.dataUpdatedAt,
    live.errorUpdatedAt,
    ready.errorUpdatedAt,
  )

  return (
    <>
      <div className="page-title">
        <div>
          <h1>Overview</h1>
          <p>Gateway status and engineering tools</p>
        </div>
        <div className="refresh">
          {!busy && checked > 0 && <span>Checked {new Date(checked).toLocaleTimeString()}</span>}
          <Button
            disabled={busy}
            onClick={() => {
              void live.refetch()
              void ready.refetch()
            }}
          >
            <RefreshCw className={busy ? 'motion-safe:animate-spin' : ''} size={16} />
            Refresh
          </Button>
        </div>
      </div>
      <Card className="health" aria-labelledby="health-title" aria-live="polite" aria-busy={busy}>
        <div className="health-summary">
          <h2 id="health-title" className="eyebrow flex items-center gap-2">
            <Activity size={18} />
            Gateway health
          </h2>
          <div className="indicator" data-state={state}>
            {titles[state]}
          </div>
          <p>{detail}</p>
        </div>
        <div className="checks">
          <CheckRow
            icon={Server}
            name="Gateway"
            value={live.isFetching ? 'checking' : live.isSuccess ? live.data : undefined}
          />
          <CheckRow
            icon={Layers}
            name="Redis"
            value={ready.isFetching ? 'checking' : checks?.redis}
          />
          <CheckRow
            icon={Database}
            name="PostgreSQL"
            value={ready.isFetching ? 'checking' : checks?.postgres}
          />
        </div>
      </Card>
    </>
  )
}
