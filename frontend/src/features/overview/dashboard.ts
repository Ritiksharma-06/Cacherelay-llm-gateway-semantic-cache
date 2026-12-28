import type { Entry, Usage } from '../../api/usage'

export const ranges = [
  { label: 'Last 15 minutes', seconds: 900 },
  { label: 'Last hour', seconds: 3600 },
  { label: 'Last 24 hours', seconds: 86400 },
] as const

export function summarize(entries: Entry[]) {
  const chats = entries.filter(({ route }) => route === 'chat')
  const successful = chats.filter(({ status }) => status >= 200 && status < 300)
  const count = (cache: Entry['cache']) =>
    successful.filter((entry) => entry.cache === cache).length
  const exact = count('EXACT_HIT')
  const semantic = count('SEMANTIC_HIT')
  const misses = count('MISS')
  const eligible = exact + semantic + misses
  const latency = chats.map((entry) => entry.latency).sort((a, b) => a - b)
  const percentile = (p: number) => latency[Math.ceil(latency.length * p) - 1] ?? null
  const attempts = chats.flatMap((entry) => entry.attempts)
  const tokenTotal = (direction: 'input' | 'output') => {
    if (attempts.length === 0 || attempts.some((attempt) => attempt[direction] === null))
      return null
    const total = attempts.reduce((sum, attempt) => sum + (attempt[direction] ?? 0), 0)
    return Number.isSafeInteger(total) ? total : null
  }
  return {
    total: chats.length,
    success: successful.length,
    failed: chats.length - successful.length,
    exact,
    semantic,
    misses,
    coalesced: count('COALESCED'),
    bypass: count('BYPASS'),
    hitRate: eligible ? (exact + semantic) / eligible : null,
    calls: attempts.filter(({ kind }) => kind === 'generation').length,
    rateLimited: chats.filter(({ status }) => status === 429).length,
    p50: percentile(0.5),
    p95: percentile(0.95),
    p99: percentile(0.99),
    input: tokenTotal('input'),
    output: tokenTotal('output'),
  }
}

export type Summary = ReturnType<typeof summarize>

export function windowData(page: Usage, seconds: number, alias = '') {
  const start = Math.max(page.start, page.end - seconds * 1000)
  const entries = page.entries.filter(
    (entry) => entry.time >= start && (!alias || entry.alias === alias),
  )
  const oldest = page.entries.at(-1)?.time
  // At a tied cutoff timestamp, unreturned rows could belong to this window.
  const truncated = page.capped && oldest !== undefined && oldest >= start
  const summary = summarize(entries)
  const width = (page.end - start) / 6
  const bins = Array.from({ length: 6 }, (_, index) => {
    const from = start + index * width
    const to = index === 5 ? page.end : start + (index + 1) * width
    const partial = truncated && oldest >= from
    return {
      from,
      to,
      summary: partial
        ? null
        : summarize(
            entries.filter(
              ({ time }) => time >= from && (time < to || (index === 5 && time === to)),
            ),
          ),
    }
  })
  return {
    start,
    entries,
    summary,
    truncated,
    rps: truncated ? null : summary.total / ((page.end - start) / 1000),
    bins,
  }
}

export type Bin = ReturnType<typeof windowData>['bins'][number]
