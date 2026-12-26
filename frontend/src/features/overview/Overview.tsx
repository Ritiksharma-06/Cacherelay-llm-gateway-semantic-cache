import { useIsFetching, useQueryClient } from '@tanstack/react-query'
import { ArrowUpRight, RefreshCw } from 'lucide-react'
import { Link } from 'react-router-dom'
import { GatewayError } from '../../api/client'
import { tools } from '../../app/navigation'
import { Button, Planned } from '../../components/ui'
import { DashboardUsage } from './DashboardUsage'
import { GatewayHealth } from './GatewayHealth'

export function Overview() {
  const client = useQueryClient()
  const predicate = ({
    queryKey,
    state,
  }: {
    queryKey: readonly unknown[]
    state: { error: unknown }
  }) =>
    queryKey[0] === 'health' ||
    (queryKey[0] === 'dashboard' &&
      !(
        state.error instanceof GatewayError &&
        (state.error.status === 401 || state.error.status === 403)
      ))
  const busy = useIsFetching({ predicate }) > 0
  return (
    <>
      <div className="page-title">
        <div>
          <h1>Overview</h1>
          <p>Gateway health and tenant activity</p>
        </div>
        <div className="refresh">
          <Button
            disabled={busy}
            onClick={() =>
              void client.refetchQueries({ type: 'active', predicate }, { cancelRefetch: false })
            }
          >
            <RefreshCw
              className={busy ? 'motion-safe:animate-spin' : ''}
              size={16}
              aria-hidden="true"
            />
            Refresh
          </Button>
        </div>
      </div>
      <GatewayHealth />
      <DashboardUsage />
      <section className="tools" aria-labelledby="tools-heading">
        <div className="flex items-center gap-3">
          <h2 id="tools-heading">Console tools</h2>
          <Planned>7A.2</Planned>
        </div>
        <div className="tool-grid">
          {tools.map(({ path, title, icon: Icon, description }) => (
            <Link className="card tool" key={path} to={path}>
              <div className="flex items-center justify-between">
                <span className="tool-icon">
                  <Icon size={21} />
                </span>
                <ArrowUpRight size={18} aria-hidden="true" />
              </div>
              <h3>{title}</h3>
              <p>{description}</p>
            </Link>
          ))}
        </div>
      </section>
    </>
  )
}
