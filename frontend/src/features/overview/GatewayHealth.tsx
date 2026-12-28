import { useQuery } from '@tanstack/react-query'
import { Activity, Database, Layers, Server, type LucideIcon } from 'lucide-react'
import { health } from '../../api/health'
import { GatewayError } from '../../api/client'
import { Card } from '../../components/ui'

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
    refetchInterval: 15_000,
    staleTime: 30_000,
    refetchOnWindowFocus: false,
    queryKey: ['health', 'live'],
    queryFn: ({ signal }) => health.live(signal),
  })
  const ready = useQuery({
    refetchInterval: 15_000,
    staleTime: 30_000,
    refetchOnWindowFocus: false,
    queryKey: ['health', 'ready'],
    queryFn: ({ signal }) => health.ready(signal),
  })
  const busy = live.isPending || ready.isPending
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
      ? 'Degraded · A dependency failed its readiness check.'
      : error
        ? failureMessage(error)
        : 'The gateway is responding and both dependencies are up.'
  const checked = Math.min(live.dataUpdatedAt, ready.dataUpdatedAt)

  return (
    <Card className="health" aria-labelledby="health-title">
      <div className="health-summary">
        <h2 id="health-title" className="eyebrow flex items-center gap-2">
          <Activity size={18} aria-hidden="true" />
          Gateway health
        </h2>
        <div role="status">
          <div className="indicator" data-state={state}>
            {titles[state]}
          </div>
          <p>{detail}</p>
        </div>
        {checked > 0 && (
          <p className="dashboard-note">
            Last successful refresh {new Date(checked).toLocaleTimeString()}
            {(error || live.isStale || ready.isStale) && ' · Checks may be stale'}
          </p>
        )}
      </div>
      <div className="checks">
        <CheckRow
          icon={Server}
          name="Gateway"
          value={live.isPending ? 'checking' : live.isSuccess ? live.data : undefined}
        />
        <CheckRow icon={Layers} name="Redis" value={ready.isPending ? 'checking' : checks?.redis} />
        <CheckRow
          icon={Database}
          name="PostgreSQL"
          value={ready.isPending ? 'checking' : checks?.postgres}
        />
      </div>
    </Card>
  )
}
