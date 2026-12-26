import { useState } from 'react'
import { ArrowDown, ArrowRight } from 'lucide-react'
import { Card, Button } from '../../components/ui'
import { components, scenarios, type Component } from './components'

export function Architecture() {
  const [index, setIndex] = useState(0)
  const [selected, select] = useState<Component>('client')
  const scenario = scenarios[index]!
  const [name, technology, io, files, tradeoff] = components[selected]
  return (
    <>
      <div className="page-title">
        <div>
          <h1>Architecture Explorer</h1>
          <p>Conceptual paths through the implemented gateway.</p>
        </div>
      </div>
      <div className="console-stack">
        <Card className="console-panel">
          <label className="self-start">
            Conceptual scenario
            <select
              value={index}
              onChange={(event) => {
                const next = Number(event.target.value)
                setIndex(next)
                select(scenarios[next]!.path[0]!)
              }}
            >
              {scenarios.map(({ name }, i) => (
                <option key={name} value={i}>
                  {name}
                </option>
              ))}
            </select>
          </label>
          <p>{scenario.detail}</p>
          <ol className="architecture-path" aria-label="Conceptual request path">
            {scenario.path.map((id, i) => (
              <li key={id + i}>
                {i > 0 && (
                  <ArrowRight className="architecture-arrow" size={16} aria-hidden="true" />
                )}
                <Button aria-pressed={selected === id} onClick={() => select(id)}>
                  {components[id][0]}
                </Button>
              </li>
            ))}
          </ol>
          <p>Accounting and observability receive gateway events alongside request handling.</p>
          <div className="console-actions">
            <ArrowDown size={16} aria-hidden="true" />
            {(['accounting', 'observability'] as const).map((id) => (
              <Button key={id} aria-pressed={selected === id} onClick={() => select(id)}>
                {components[id][0]}
              </Button>
            ))}
          </div>
        </Card>
        <div className="console-columns">
          <Card className="console-panel">
            <h2>Components</h2>
            <div className="console-actions">
              {(Object.keys(components) as Component[]).map((id) => (
                <Button key={id} aria-pressed={selected === id} onClick={() => select(id)}>
                  {components[id][0]}
                </Button>
              ))}
            </div>
          </Card>
          <Card className="console-panel" aria-live="polite">
            <h2>{name}</h2>
            <dl className="console-metrics">
              <div>
                <dt>Technology</dt>
                <dd>{technology}</dd>
              </div>
              <div>
                <dt>Responsibility and data flow</dt>
                <dd>{io}</dd>
              </div>
              <div>
                <dt>Implementation files</dt>
                <dd>
                  <code>{files}</code>
                </dd>
              </div>
              <div>
                <dt>Failure behavior and trade-offs</dt>
                <dd>{tradeoff}</dd>
              </div>
            </dl>
          </Card>
        </div>
      </div>
    </>
  )
}
