import { ArrowUpRight, ChartSpline } from 'lucide-react'
import { Link } from 'react-router-dom'
import { tools } from '../../app/navigation'
import { Card, Planned } from '../../components/ui'
import { GatewayHealth } from './GatewayHealth'

export function Overview() {
  return (
    <>
      <GatewayHealth />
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
      <Card className="metrics flex flex-wrap items-center gap-4">
        <ChartSpline className="text-muted" size={22} />
        <div className="flex-1 basis-56">
          <h3>Operational metrics</h3>
          <p>Throughput, cache hit rates and latency charts are pending.</p>
        </div>
        <Planned>7A.1</Planned>
      </Card>
    </>
  )
}
