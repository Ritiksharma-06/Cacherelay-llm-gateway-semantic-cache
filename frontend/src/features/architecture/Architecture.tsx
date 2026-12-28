import { useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import {
  BookOpen,
  ChevronsRight,
  FlaskConical,
  Pause,
  Play,
  RotateCcw,
  StepBack,
  StepForward,
  Workflow,
} from 'lucide-react'
import { useWorkspace } from '../../app/session'
import { Button } from '../../components/ui'
import { components, scenarios, type Component } from './components'
import { describeStep, nodes } from './map'
import { SystemMap } from './SystemMap'
import { Engineering } from './Engineering'
import { Stories } from './Stories'
import './explorer.css'

function Simulation() {
  const { session } = useWorkspace()
  const [index, setIndex] = useState(0)
  const [step, setStep] = useState(0)
  const [playing, setPlaying] = useState(false)
  const [speed, setSpeed] = useState(1)
  const [selected, select] = useState<Component>('client')
  const [expanded, setExpanded] = useState(false)
  const [details, setDetails] = useState(false)
  const modal = useRef<HTMLDialogElement>(null)
  const detailPanel = useRef<HTMLDetailsElement>(null)
  const restoreFocus = useRef(false)
  const scenario = scenarios[index]!
  const current = scenario.path[step]!
  const last = scenario.path.length - 1
  const delay = 2400 / speed
  const [name, technology, io, files, tradeoff] = components[selected]
  const [, Icon, , responsibility, scale] = nodes[selected]

  useEffect(() => {
    if (!playing) return
    const timer = setTimeout(() => {
      const next = step + 1
      setStep(next)
      select(scenario.path[next]!)
      if (next === last) setPlaying(false)
    }, delay)
    return () => clearTimeout(timer)
  }, [playing, step, scenario, delay, last])

  useEffect(() => {
    if (expanded) modal.current?.showModal()
    else if (restoreFocus.current) {
      detailPanel.current
        ?.closest('.sim-board')
        ?.querySelector<HTMLButtonElement>('[aria-label="Fullscreen view"]')
        ?.focus()
      restoreFocus.current = false
    }
  }, [expanded])

  function jump(next: number) {
    setPlaying(false)
    setStep(next)
    select(scenario.path[next]!)
  }

  function inspect(id: Component) {
    setPlaying(false)
    select(id)
    setDetails(true)
    requestAnimationFrame(() => detailPanel.current?.scrollIntoView({ block: 'nearest' }))
    const position = scenario.path.indexOf(id)
    if (position >= 0 && current !== id) setStep(position)
  }

  const board = (
    <div className="sim-board">
      <div className="sim-bar">
        {expanded && <strong>Conceptual Simulation</strong>}
        <label>
          <span className="sr-only">Conceptual scenario</span>
          <select
            value={index}
            onChange={(e) => {
              setIndex(Number(e.target.value))
              jump(0)
            }}
          >
            {scenarios.map(({ name }, i) => (
              <option key={name} value={i}>
                {name}
              </option>
            ))}
          </select>
        </label>
        <div className="transport">
          <Button
            className="icon-button"
            title="Reset simulation"
            aria-label="Reset simulation"
            onClick={() => jump(0)}
          >
            <RotateCcw />
          </Button>
          <Button
            className="icon-button"
            aria-label="Previous step"
            disabled={!step}
            onClick={() => jump(step - 1)}
          >
            <StepBack />
          </Button>
          <Button
            className="play-button"
            onClick={() => {
              if (step === last) jump(0)
              else select(current)
              setPlaying(!playing)
            }}
          >
            {playing ? <Pause size={15} /> : <Play size={15} fill="currentColor" />}
            {playing ? 'Pause' : 'Play'}
          </Button>
          <Button
            className="icon-button"
            aria-label="Next step"
            disabled={step === last}
            onClick={() => jump(step + 1)}
          >
            <StepForward />
          </Button>
          <select
            aria-label="Playback speed"
            value={speed}
            onChange={(e) => setSpeed(Number(e.target.value))}
          >
            {[0.5, 1, 1.5, 2].map((value) => (
              <option key={value} value={value}>
                {value}×
              </option>
            ))}
          </select>
        </div>
      </div>
      <div className="sim-readout" role="status" aria-atomic="true">
        <Icon size={24} />
        <div>
          <h2>{name}</h2>
          <p>{selected === current ? describeStep(scenario, step) : responsibility}</p>
        </div>
        <span>
          {selected === current
            ? 'Step ' + (step + 1) + ' / ' + scenario.path.length
            : 'Inspecting'}
        </span>
      </div>
      <div className="sim-progress" aria-hidden="true">
        {scenario.path.map((id, i) => (
          <i key={i + id} data-done={i <= step} />
        ))}
      </div>
      <SystemMap
        {...{ scenario, step, selected, delay, playing, expanded }}
        onSelect={inspect}
        onExpand={() => (expanded ? modal.current?.close() : setExpanded(true))}
      />
      <details
        ref={detailPanel}
        className="component-detail"
        id="component-detail"
        open={details}
        onToggle={(event) => setDetails(event.currentTarget.open)}
      >
        <summary>
          Inside {name} <span>{technology}</span>
        </summary>
        <dl>
          {[
            ['Responsibility', responsibility],
            ['Implementation and data flow', io],
            ['Failure modes and trade-offs', tradeoff],
            ['Scaling', scale],
          ].map(([label, value]) => (
            <div key={label}>
              <dt>{label}</dt>
              <dd>{value}</dd>
            </div>
          ))}
        </dl>
        <div className="source-files">
          {files.split(' · ').map((file) => (
            <code key={file}>{file}</code>
          ))}
        </div>
      </details>
    </div>
  )
  return (
    <>
      {expanded ? (
        <dialog
          className="sim-full"
          aria-label="Conceptual Simulation"
          ref={modal}
          onClose={() => {
            restoreFocus.current = true
            setExpanded(false)
          }}
        >
          {board}
        </dialog>
      ) : (
        board
      )}
      <section className="outcome">
        <div>
          <h2>
            Expected outcome <code>{scenario.outcome}</code>
          </h2>
          <p>{scenario.detail}</p>
        </div>
        {session && (
          <Link className="button" to={scenario.outcome === 'COALESCED' ? '/demo' : '/playground'}>
            Open live tools
            <ChevronsRight size={16} />
          </Link>
        )}
      </section>
    </>
  )
}

const sections = [
  ['simulation', 'Conceptual Simulation', Workflow],
  ['systems', 'Distributed systems', FlaskConical],
  ['engineering', 'Engineering Deep Dive', BookOpen],
] as const

export function Architecture() {
  const [params] = useSearchParams()
  const active = sections.find(([id]) => id === params.get('view'))?.[0] ?? 'simulation'
  return (
    <div className="explorer">
      <div className="page-title">
        <div>
          <h1>Architecture Explorer</h1>
          <p>Follow a request from the client to a cached answer or a model provider.</p>
        </div>
      </div>
      <div className="explorer-links" role="group" aria-label="Architecture views">
        {sections.map(([id, title, Icon]) => (
          <Link key={id} to={'?view=' + id} aria-current={active === id ? 'page' : undefined}>
            <Icon size={17} />
            {title}
          </Link>
        ))}
      </div>
      {active === 'simulation' ? (
        <Simulation />
      ) : active === 'systems' ? (
        <Stories />
      ) : (
        <Engineering />
      )}
    </div>
  )
}
