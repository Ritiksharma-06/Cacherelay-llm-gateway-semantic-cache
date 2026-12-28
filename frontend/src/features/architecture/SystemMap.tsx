import { useEffect, useLayoutEffect, useRef, useState, type CSSProperties } from 'react'
import { Expand, Minimize, Minus, Plus, Scan, RotateCcw } from 'lucide-react'
import { Button } from '../../components/ui'
import { components, type Component } from './components'
import { layout, nodes, type Scenario } from './map'

const ids: Component[] = [
  'client',
  'gateway',
  'validation',
  'auth',
  'registry',
  'policy',
  'limiter',
  'fingerprint',
  'exact',
  'semantic',
  'embedding',
  'search',
  'flight',
  'lease',
  'breaker',
  'providers',
  'retry',
  'accounting',
  'observability',
]
const boxWidth = 164
const boxHeight = 64
function position(id: Component, compact: boolean) {
  if (compact) {
    const index = ids.indexOf(id)
    const row = Math.floor(index / 3)
    const col = row % 2 === 0 ? index % 3 : 2 - (index % 3)
    return { x: 100 + col * 200, y: 62 + row * 102 }
  }
  const row = layout.findIndex((line) => line.includes(id))
  let col = layout[row]!.indexOf(id)
  if (row === 3 && col > 1) col++
  return { x: (col + 0.5) * 200, y: 62 + row * 102 }
}

function line(from: Component, to: Component, compact: boolean) {
  const a = position(from, compact)
  const b = position(to, compact)
  if (!compact) {
    if (from === 'providers' && to === 'exact') return 'M900 400 V421 H8 V211 H248 V199'
    if (from === 'lease' && to === 'exact') return 'M700 234 V218 H305 V199'
    if (from === 'exact' && to === 'flight') return 'M358 196 V208 H500 V231'
    if (from === 'exact' && to === 'breaker') return 'M380 186 H400 V225 H900 V231'
    if (from === 'retry') return 'M700 336 V317 H848 V301'
  } else {
    if (from === 'providers' && to === 'exact') return 'M500 604 V630 H7 V215 H540 V233'
    if (from === 'exact' && to === 'flight') return 'M443 298 V310 H202 V424 H100 V435'
    if (from === 'lease' && to === 'exact') return 'M300 438 V416 H400 V320 H540 V301'
    if (from === 'exact' && to === 'breaker') return 'M550 298 V315 H593 V420 H550 V435'
    if (from === 'limiter' && to === 'breaker') return 'M18 266 H8 V417 H500 V435'
    if (from === 'retry') return 'M300 540 V524 H450 V505'
  }
  const dx = Math.sign(b.x - a.x)
  const dy = Math.sign(b.y - a.y)
  if (a.y === b.y && Math.abs(a.x - b.x) === 200)
    return 'M' + (a.x + (dx * boxWidth) / 2) + ' ' + a.y + ' H' + (b.x - dx * (boxWidth / 2 + 3))
  if (a.x === b.x && Math.abs(a.y - b.y) === 102)
    return 'M' + a.x + ' ' + (a.y + (dy * boxHeight) / 2) + ' V' + (b.y - dy * (boxHeight / 2 + 3))
  // Non-adjacent hops travel through the gutters between rows.
  const side = dy || -1
  const startY = a.y + (side * boxHeight) / 2
  const endY = b.y - side * (boxHeight / 2 + 3)
  if (!dy) return 'M' + a.x + ' ' + startY + ' v-19 H' + b.x + ' V' + (b.y - boxHeight / 2 - 3)
  if (Math.abs(b.y - a.y) > 102) {
    const gutter = b.x - 100
    return (
      'M' +
      a.x +
      ' ' +
      startY +
      ' v' +
      19 * side +
      ' H' +
      gutter +
      ' V' +
      (b.y - side * 51) +
      ' H' +
      b.x +
      ' V' +
      endY
    )
  }
  return 'M' + a.x + ' ' + startY + ' v' + 19 * side + ' H' + b.x + ' V' + endY
}

const baseEdges: [Component, Component][] = [
  ['client', 'gateway'],
  ['gateway', 'validation'],
  ['validation', 'auth'],
  ['auth', 'registry'],
  ['registry', 'policy'],
  ['policy', 'limiter'],
  ['limiter', 'fingerprint'],
  ['fingerprint', 'exact'],
  ['exact', 'semantic'],
  ['semantic', 'embedding'],
  ['embedding', 'search'],
  ['search', 'flight'],
  ['flight', 'lease'],
  ['lease', 'exact'],
  ['exact', 'breaker'],
  ['breaker', 'providers'],
  ['providers', 'retry'],
  ['retry', 'breaker'],
]

export function SystemMap({
  scenario,
  step,
  selected,
  onSelect,
  expanded,
  onExpand,
  delay,
  playing,
}: {
  scenario: Scenario
  step: number
  selected: Component
  onSelect: (id: Component) => void
  expanded: boolean
  onExpand: () => void
  delay: number
  playing: boolean
}) {
  const viewport = useRef<HTMLDivElement>(null)
  const drag = useRef<{ x: number; y: number; left: number; top: number } | null>(null)
  const [available, setAvailable] = useState({ width: 1000, height: Infinity })
  const compact = available.width < 680
  const width = compact ? 600 : 1000
  const height = compact ? 716 : 430
  const [zoom, setZoom] = useState<number | null>(null)
  const fittedScale = Math.min(available.width / width, (available.height - 1) / height, 1.2)
  const scale = zoom ?? fittedScale
  const current = scenario.path[step]!
  const next = scenario.path[step + 1]
  const edges = baseEdges.slice()
  for (let i = 1; i < scenario.path.length; i++) {
    const from = scenario.path[i - 1]!
    const to = scenario.path[i]!
    if (!edges.some(([a, b]) => a === from && b === to)) edges.push([from, to])
  }
  useLayoutEffect(() => {
    const element = viewport.current!
    const measure = () => {
      const width = element.clientWidth
      const height = Number.parseFloat(getComputedStyle(element).maxHeight)
      setAvailable((previous) =>
        previous.width === width && previous.height === height ? previous : { width, height },
      )
    }
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(element)
    window.addEventListener('resize', measure)
    return () => {
      observer.disconnect()
      window.removeEventListener('resize', measure)
    }
  }, [])
  useEffect(() => {
    const element = viewport.current!
    const { x, y } = position(selected, compact)
    element.scrollLeft = x * scale - element.clientWidth / 2
    element.scrollTop = y * scale - element.clientHeight / 2
  }, [selected, scale, step, compact])
  const controls = [
    ['Zoom out', Minus, () => setZoom(Math.max(0.35, scale - 0.2))],
    ['Zoom in', Plus, () => setZoom(Math.min(2.5, scale + 0.2))],
    ['Fit to view', Scan, () => setZoom(null)],
    [
      'Reset view',
      RotateCcw,
      () => {
        setZoom(null)
        viewport.current?.scrollTo(0, 0)
      },
    ],
    [expanded ? 'Exit fullscreen' : 'Fullscreen view', expanded ? Minimize : Expand, onExpand],
  ] as const
  return (
    <>
      <div className="map-toolbar">
        <div className="map-key">
          <span>Request path</span>
          <span>Skipped</span>
          <span>Side effects</span>
        </div>
        <div className="map-tools">
          {controls.map(([label, Icon, action]) => (
            <Button
              key={label}
              aria-label={label}
              title={label}
              className="icon-button"
              onClick={action}
            >
              <Icon size={17} />
            </Button>
          ))}
        </div>
      </div>
      <div
        ref={viewport}
        className="map-viewport"
        tabIndex={0}
        role="region"
        aria-label="System architecture. Drag or use arrow keys to pan."
        onPointerDown={(event) => {
          if (
            event.pointerType !== 'mouse' ||
            event.button !== 0 ||
            (event.target as Element).closest('button')
          )
            return
          const el = event.currentTarget
          el.setPointerCapture(event.pointerId)
          drag.current = {
            x: event.clientX,
            y: event.clientY,
            left: el.scrollLeft,
            top: el.scrollTop,
          }
        }}
        onPointerMove={(event) => {
          if (!drag.current) return
          const { x, y, left, top } = drag.current
          event.currentTarget.scrollTo(left + x - event.clientX, top + y - event.clientY)
        }}
        onLostPointerCapture={() => {
          drag.current = null
        }}
      >
        <div className="map-size" style={{ width: width * scale, height: height * scale }}>
          <div className="system-map" style={{ width, height, zoom: scale }}>
            <svg aria-hidden="true" viewBox={'0 0 ' + width + ' ' + height}>
              <defs>
                {['active', 'idle', 'side'].map((kind) => (
                  <marker
                    key={kind}
                    id={'arrow-' + kind}
                    markerWidth="5"
                    markerHeight="6"
                    refX="4"
                    refY="3"
                    orient="auto"
                  >
                    <path className={'arrow ' + kind} d="M0,0 L5,3 L0,6 Z" />
                  </marker>
                ))}
              </defs>
              {edges.map(([from, to]) => {
                const active = scenario.path.some(
                  (id, i) => id === from && scenario.path[i + 1] === to,
                )
                const kind = active ? 'active' : 'idle'
                const d = line(from, to, compact)
                return (
                  <g
                    key={from + to}
                    className={current === from && next === to ? 'current-hop' : undefined}
                  >
                    <path className={'wire ' + kind} markerEnd={'url(#arrow-' + kind + ')'} d={d} />
                    {current === from && next === to && (
                      <circle
                        key={step}
                        className="packet"
                        r="6"
                        style={{
                          offsetPath: 'path("' + d + '")',
                          animationDuration: delay + 'ms',
                          animationPlayState: playing ? 'running' : 'paused',
                        }}
                      />
                    )}
                  </g>
                )
              })}
              {compact ? (
                <g>
                  <text x="358" y="690" textAnchor="middle">
                    Gateway events
                  </text>
                  <path className="wire side" d="M358 670 V651 H186" markerEnd="url(#arrow-side)" />
                  <path
                    className="wire side"
                    d="M230 651 V619 H100 V608"
                    markerEnd="url(#arrow-side)"
                  />
                </g>
              ) : (
                <g>
                  <path className="wire side" d="M205 323 H100 V332" markerEnd="url(#arrow-side)" />
                  <path className="wire side" d="M205 323 H300 V332" markerEnd="url(#arrow-side)" />
                  <text x="200" y="315" textAnchor="middle">
                    Gateway events
                  </text>
                </g>
              )}
            </svg>
            <ul aria-label="Conceptual request path">
              {ids.map((id) => {
                const [label, Icon, group] = nodes[id]
                const { x, y } = position(id, compact)
                const active = scenario.path.includes(id)
                return (
                  <li
                    key={id}
                    style={
                      {
                        left: x - boxWidth / 2,
                        top: y - boxHeight / 2,
                        width: boxWidth,
                        height: boxHeight,
                      } as CSSProperties
                    }
                  >
                    <button
                      type="button"
                      className="system-node"
                      data-group={group}
                      data-skipped={!active && group !== 'data'}
                      aria-pressed={selected === id}
                      aria-label={
                        components[id][0].toLowerCase().includes(label.toLowerCase())
                          ? components[id][0]
                          : label + ' · ' + components[id][0]
                      }
                      aria-controls="component-detail"
                      aria-current={current === id ? 'step' : undefined}
                      onClick={() => onSelect(id)}
                    >
                      <Icon size={23} />
                      <span>{label}</span>
                    </button>
                  </li>
                )
              })}
            </ul>
          </div>
        </div>
      </div>
    </>
  )
}
