import { maxBatch } from '../../app/session'
import type { Submission } from '../../api/chat'

export type LiveScenario = 'exact' | 'semantic' | 'concurrent' | 'bypass'

export function demoJobs(kind: LiveScenario, nonce: string = crypto.randomUUID()): Submission[] {
  const seed: Submission = {
    mode: kind === 'semantic' ? 'semantic' : 'exact',
    label: 'Exact request · fresh prompt',
    body: {
      model: 'fake-chat',
      temperature: 0,
      top_p: 1,
      max_tokens: 64,
      messages: [{ role: 'user', content: 'CacheRelay demo ' + nonce }],
    },
  }
  switch (kind) {
    case 'semantic':
      return ['How do I start a backup?', 'How can I begin a backup?'].map((content, index) => ({
        ...seed,
        label: index === 0 ? 'FAQ seed' : 'FAQ paraphrase',
        body: { ...seed.body, messages: [{ role: 'user', content }] },
      }))
    case 'concurrent':
      return Array.from({ length: maxBatch }, (_, i) => ({
        ...seed,
        label: 'Concurrent request ' + (i + 1),
      }))
    case 'bypass':
      return [
        { ...seed, mode: 'off', label: 'Cache off' },
        seed,
        { ...seed, label: 'Exact repeat' },
      ]
    case 'exact':
      return [seed, { ...seed, label: 'Exact repeat' }]
  }
}

export function matchesScenario(kind: LiveScenario, outcomes: string[]) {
  if (kind === 'concurrent') {
    return (
      outcomes.length === maxBatch &&
      outcomes.filter((value) => value === 'MISS').length === 1 &&
      outcomes.every((value) => ['MISS', 'COALESCED', 'EXACT_HIT'].includes(value))
    )
  }
  const expected = {
    exact: ['MISS', 'EXACT_HIT'],
    semantic: ['MISS', 'SEMANTIC_HIT'],
    bypass: ['BYPASS', 'MISS', 'EXACT_HIT'],
  }[kind]
  return (
    outcomes.length === expected.length && outcomes.every((outcome, i) => outcome === expected[i])
  )
}
