import { describe, expect, it } from 'vitest'
import { demoJobs, matchesScenario } from './scenarios'

describe('lab traffic', () => {
  it('uses only fixed fake-model requests with a small hard cap', () => {
    for (const kind of ['exact', 'semantic', 'concurrent', 'bypass'] as const) {
      const jobs = demoJobs(kind, 'fixture')
      expect(jobs.length).toBeLessThanOrEqual(3)
      expect(jobs.every(({ body }) => body.model === 'fake-chat' && body.max_tokens === 64)).toBe(
        true,
      )
    }
    const jobs = demoJobs('concurrent', 'fixture')
    expect(jobs).toHaveLength(3)
    expect(jobs.every(({ body }) => JSON.stringify(body) === JSON.stringify(jobs[0]?.body))).toBe(
      true,
    )
  })

  it('accepts late exact readers and rejects duplicate generation or incomplete runs', () => {
    expect(matchesScenario('concurrent', ['COALESCED', 'EXACT_HIT', 'MISS'])).toBe(true)
    expect(matchesScenario('concurrent', ['MISS', 'MISS', 'COALESCED'])).toBe(false)
    expect(matchesScenario('semantic', ['MISS'])).toBe(false)
  })
})
