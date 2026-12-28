import { expect, it } from 'vitest'
import { components, scenarios } from './components'

it('maps conceptual outcomes to code-backed paths and keeps side effects off the main path', () => {
  const paths = Object.fromEntries(scenarios.map(({ name, path }) => [name, path]))
  expect(paths['Exact cache hit']?.slice(-2)).toEqual(['fingerprint', 'exact'])
  expect(paths['Semantic cache hit']?.slice(-4)).toEqual([
    'exact',
    'semantic',
    'embedding',
    'search',
  ])
  expect(paths['Semantic cache rejection']?.slice(-7)).toEqual([
    'search',
    'flight',
    'lease',
    'exact',
    'breaker',
    'providers',
    'exact',
  ])
  expect(paths['Rate-limit rejection']?.at(-1)).toBe('limiter')
  expect(paths['Cache bypass']).not.toContain('fingerprint')
  expect(paths['Exact cache miss']?.slice(-6)).toEqual([
    'flight',
    'lease',
    'exact',
    'breaker',
    'providers',
    'exact',
  ])
  expect(paths['Single-flight request coalescing']?.slice(-3)).toEqual(['flight', 'lease', 'exact'])
  expect(paths['Provider failover']?.slice(-4)).toEqual([
    'providers',
    'retry',
    'breaker',
    'providers',
  ])
  for (const { path } of scenarios) {
    expect(path.slice(0, 7)).toEqual([
      'client',
      'gateway',
      'validation',
      'auth',
      'registry',
      'policy',
      'limiter',
    ])
    expect(path.every((id) => id in components)).toBe(true)
    expect(path).not.toContain('accounting')
  }
})
