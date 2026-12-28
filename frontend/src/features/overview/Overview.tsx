import { useIsFetching, useQueryClient } from '@tanstack/react-query'
import { ArrowUpRight, RefreshCw } from 'lucide-react'
import { Link, useSearchParams } from 'react-router-dom'
import { Introduction } from './Introduction'
import { tools } from '../../app/navigation'
import { ConnectKey, useWorkspace } from '../../app/session'
import { Button } from '../../components/ui'
import { DashboardUsage } from './DashboardUsage'
import { GatewayHealth } from './GatewayHealth'

export function Overview() {
  const { session } = useWorkspace()
  const [params] = useSearchParams()
  if (params.get('view') === 'project' || (!session && params.get('live') !== '1'))
    return <Introduction />
  if (import.meta.env.MODE === 'public')
    return (
      <>
        <h1>Overview</h1>
        <ConnectKey />
        <Link className="button mt-4" to="/?view=project">
          Project introduction
        </Link>
      </>
    )
  return <LiveOverview />
}

function LiveOverview() {
  const client = useQueryClient()
  const predicate = ({ queryKey }: { queryKey: readonly unknown[] }) =>
    queryKey[0] === 'health' || queryKey[0] === 'dashboard'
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
      <div className="console-actions">
        <Link className="button" to="/?view=project">
          Project introduction
        </Link>
        <Link className="button" to="/docs">
          Local setup and development keys
        </Link>
        <Link className="button" to="/architecture">
          Explore Architecture
        </Link>
      </div>
      <section className="tools" aria-labelledby="tools-heading">
        <div className="flex items-center gap-3">
          <h2 id="tools-heading">Console tools</h2>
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
