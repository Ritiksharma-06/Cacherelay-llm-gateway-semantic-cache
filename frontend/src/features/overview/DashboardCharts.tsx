import { Card } from '../../components/ui'
import type { Bin, Summary } from './dashboard'

type Series = { key: keyof Summary; label: string; color: string }
const blue = 'var(--blue)'
const chartTime = new Intl.DateTimeFormat(undefined, {
  month: 'short',
  day: 'numeric',
  hour: '2-digit',
  minute: '2-digit',
  second: '2-digit',
})
const number = new Intl.NumberFormat(undefined, { maximumFractionDigits: 3 })

export function display(value: number | null, unit = '') {
  return value === null ? 'Unavailable' : number.format(value) + unit
}

const definitions: { title: string; unit: string; series: Series[] }[] = [
  {
    title: 'Request traffic',
    unit: 'requests',
    series: [{ key: 'total', label: 'Requests', color: blue }],
  },
  {
    title: 'Cache outcomes',
    unit: 'responses',
    series: [
      { key: 'exact', label: 'Exact hits', color: blue },
      { key: 'semantic', label: 'Semantic hits', color: 'var(--teal)' },
      { key: 'misses', label: 'Misses', color: 'var(--warning)' },
    ],
  },
  {
    title: 'Request latency',
    unit: 'ms',
    series: [
      { key: 'p50', label: 'P50', color: blue },
      { key: 'p95', label: 'P95', color: 'var(--violet)' },
      { key: 'p99', label: 'P99', color: 'var(--warning)' },
    ],
  },
  {
    title: 'Upstream provider calls',
    unit: 'generation attempts',
    series: [{ key: 'calls', label: 'Calls', color: blue }],
  },
  {
    title: 'Token usage',
    unit: 'tokens',
    series: [
      { key: 'input', label: 'Input', color: blue },
      { key: 'output', label: 'Output', color: 'var(--teal)' },
    ],
  },
]

const advancedCache = {
  ...definitions[1]!,
  series: [
    ...definitions[1]!.series,
    { key: 'bypass', label: 'Bypasses', color: 'var(--muted)' },
    { key: 'coalesced', label: 'Coalesced', color: 'var(--violet)' },
  ] satisfies Series[],
}

export function DashboardCharts({ bins, cacheOnly }: { bins: Bin[]; cacheOnly?: boolean }) {
  return (
    <div className="dashboard-charts">
      {(cacheOnly ? [advancedCache] : definitions).map(({ title, unit, series }) => {
        const rows = bins.map(({ from, to, summary }) => ({
          from,
          to,
          values: series.map(({ key }) => summary?.[key] ?? null),
        }))
        const maximum = Math.max(
          1,
          ...rows.flatMap(({ values }) => values.map((value) => value ?? 0)),
        )
        return (
          <Card key={title} className="dashboard-panel">
            <h3>{title}</h3>
            <p>Per interval · {unit}</p>
            <ul className="chart-legend" aria-label="Legend">
              {series.map(({ label, color }) => (
                <li key={label}>
                  <i style={{ background: color }} />
                  {label}
                </li>
              ))}
            </ul>
            <div className="chart-axis" aria-hidden="true">
              <span>
                {display(maximum)} {unit}
              </span>
            </div>
            <div className="chart-plot">
              {rows.map(({ from, to, values }) => {
                const detail = series
                  .map(({ label }, i) => label + ' ' + display(values[i] ?? null))
                  .join(', ')
                const interval = chartTime.formatRange(from, to)
                return (
                  <div
                    className="chart-bin"
                    role="group"
                    key={from}
                    tabIndex={0}
                    aria-label={interval + '. ' + detail}
                  >
                    <div className="chart-tooltip" aria-hidden="true">
                      {interval}
                      <br />
                      {detail}
                    </div>
                    {values.map((value, i) => (
                      <span
                        key={series[i]!.key}
                        aria-hidden="true"
                        className={value === null ? 'chart-gap' : value === 0 ? 'chart-zero' : ''}
                        style={{
                          height: value === null ? undefined : (value / maximum) * 100 + '%',
                          background: series[i]!.color,
                        }}
                      />
                    ))}
                  </div>
                )
              })}
            </div>
            <div className="chart-axis" aria-hidden="true">
              <span>0</span>
              <span>{chartTime.formatRange(bins[0]!.from, bins[bins.length - 1]!.to)}</span>
            </div>
            <details className="chart-data">
              <summary>View {title.toLowerCase()} data</summary>
              <dl>
                {rows.map(({ from, to, values }) => (
                  <div key={from}>
                    <dt>{chartTime.formatRange(from, to)}</dt>
                    <dd>
                      {series
                        .map(({ label }, i) => label + ' ' + display(values[i] ?? null))
                        .join(' · ')}
                    </dd>
                  </div>
                ))}
              </dl>
            </details>
          </Card>
        )
      })}
    </div>
  )
}
