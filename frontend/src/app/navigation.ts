import {
  LayoutDashboard,
  SquareTerminal,
  ScanSearch,
  Workflow,
  Layers3,
  Activity,
  ChartNoAxesCombined,
  Gauge,
  FlaskConical,
  BookOpen,
} from 'lucide-react'

export const tools = [
  {
    path: '/playground',
    title: 'API Playground',
    icon: SquareTerminal,
    phase: '7A.2',
    description: 'Send prompts and compare cache behavior across requests.',
  },
  {
    path: '/inspector',
    title: 'Request Inspector',
    icon: ScanSearch,
    phase: '7A.2',
    description: 'Inspect request metadata and available trace timings.',
  },
  {
    path: '/architecture',
    title: 'Architecture Explorer',
    icon: Workflow,
    phase: '7A.2',
    description: 'Explore gateway components and follow the request path.',
  },
]

export const groups = [
  {
    label: 'Workspace',
    pages: [{ path: '/', title: 'Overview', icon: LayoutDashboard }, ...tools],
  },
  {
    label: 'Monitoring',
    pages: [
      {
        path: '/cache',
        title: 'Cache Analytics',
        icon: Layers3,
        phase: '7A.3',
        description: 'Review hit rates, bypasses and coalesced requests.',
      },
      {
        path: '/providers',
        title: 'Provider Health',
        icon: Activity,
        phase: '7A.3',
        description: 'Review provider latency, failures and circuit breaker states.',
      },
      {
        path: '/usage',
        title: 'Usage & Cost',
        icon: ChartNoAxesCombined,
        phase: '7A.3',
        description: 'Review recorded attempts, token usage and estimated costs.',
      },
    ],
  },
  {
    label: 'Resources',
    pages: [
      {
        path: '/benchmarks',
        title: 'Benchmark Explorer',
        icon: Gauge,
        phase: '7A.3',
        description: 'Compare historical workloads, replicas and cache configurations.',
      },
      {
        path: '/demo',
        title: 'Demo Lab',
        icon: FlaskConical,
        phase: '7A.3',
        description: 'Run bounded experiments in an isolated demo environment.',
      },
      {
        path: '/docs',
        title: 'API Documentation',
        icon: BookOpen,
        phase: '7A.2',
        description: 'Find gateway authentication instructions and API examples.',
      },
    ],
  },
]

export const pages = groups.flatMap((group) => group.pages)
export type Page = (typeof pages)[number]
