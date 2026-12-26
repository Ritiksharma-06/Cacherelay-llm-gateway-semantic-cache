import { expect, it } from 'vitest'
import { components, scenarios } from './components'

it('maps conceptual outcomes to code-backed paths and keeps side effects off the main path', () => {
  const paths = Object.fromEntries(scenarios.map(({ name, path }) => [name, path]))
  expect(paths['Exact cache hit']?.slice(-2)).toEqual(['fingerprint', 'exact'])
  expect(paths['Semantic cache hit']?.slice(-2)).toEqual(['exact', 'semantic'])
  expect(paths['Rate limiting']?.at(-1)).toBe('limiter')
  expect(paths['Cache bypass']).not.toContain('fingerprint')
  expect(paths['Cache miss']?.slice(-4)).toEqual(['flight', 'breaker', 'providers', 'exact'])
  expect(paths['Request coalescing']?.slice(-2)).toEqual(['flight', 'exact'])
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
