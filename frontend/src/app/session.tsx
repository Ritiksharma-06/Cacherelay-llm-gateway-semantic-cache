import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { GatewayError } from '../api/client'
import { getModels, sendChat, validate, type ChatResponse, type Submission } from '../api/chat'
import { Button, Card } from '../components/ui'

export type Session = { id: string; token: string }
export type Run = {
  id: string
  submission: Submission
  started: number
  elapsed: number
  response?: ChatResponse
  failure?: string
}
type Workspace = {
  session: Session | null
  connect: (token: string) => void
  disconnect: () => void
  execute: (
    jobs: Submission[],
    parallel?: boolean,
    budgetMs?: number,
  ) => Promise<string | undefined>
  cancel: () => void
  runs: Run[]
  busy: boolean
}

const WorkspaceContext = createContext<Workspace | null>(null)
export const maxBatch = 3

export function hasOnlyFakeAlias(aliases: string[] | undefined) {
  return aliases?.length === 1 && aliases[0] === 'fake-chat'
}

export function useWorkspace() {
  const value = useContext(WorkspaceContext)
  if (!value) throw new Error('The console session provider is missing.')
  return value
}

export function SessionProvider({ children }: { children: ReactNode }) {
  const client = useQueryClient()
  const [session, setSession] = useState<Session | null>(null)
  const [runs, setRuns] = useState<Run[]>([])
  const [busy, setBusy] = useState(false)
  const batch = useRef<AbortController | null>(null)
  useEffect(() => () => batch.current?.abort(), [])

  function disconnect() {
    batch.current?.abort()
    batch.current = null
    setBusy(false)
    if (session) {
      for (const area of ['dashboard', 'models', 'inspector', 'analytics']) {
        client.removeQueries({ queryKey: [area, session.id] })
      }
    }
    setSession(null)
    setRuns([])
  }

  async function execute(jobs: Submission[], parallel = false, budgetMs?: number) {
    if (
      !session ||
      batch.current ||
      !jobs.length ||
      jobs.length > maxBatch ||
      jobs.some((job) => validate(job, session.token))
    )
      return
    const token = session.token
    const controller = new AbortController()
    let expired = false
    const timer =
      budgetMs === undefined
        ? undefined
        : setTimeout(() => {
            expired = true
            controller.abort()
          }, budgetMs)
    batch.current = controller
    setBusy(true)

    async function perform(submission: Submission) {
      const id = crypto.randomUUID()
      const started = Date.now()
      const start = performance.now()
      let response: ChatResponse | undefined
      let failure: string | undefined
      try {
        response = await sendChat(submission, token, controller.signal)
      } catch (error) {
        failure = expired
          ? 'Browser run budget expired'
          : controller.signal.aborted
            ? 'Cancelled in browser'
            : error instanceof GatewayError && error.reason === 'timeout'
              ? 'Browser request timed out'
              : 'Gateway request failed before a valid response was available'
      }
      if (batch.current === controller) {
        const result = {
          id,
          submission,
          started,
          elapsed: performance.now() - start,
          response,
          failure,
        }
        setRuns((previous) => [...previous.slice(-19), result])
      }
      return response
    }

    try {
      if (jobs.some(({ experiment }) => experiment)) {
        try {
          const aliases = await getModels(token, controller.signal)
          if (!hasOnlyFakeAlias(aliases)) return 'Lab requires a key authorized only for fake-chat.'
        } catch {
          return expired
            ? 'Browser run budget expired before dispatch'
            : controller.signal.aborted
              ? 'Cancelled before dispatch'
              : 'Unable to verify the lab model alias.'
        }
      }
      if (controller.signal.aborted) return 'Cancelled before dispatch'
      if (parallel) await Promise.all(jobs.map(perform))
      else {
        for (const job of jobs) {
          if (controller.signal.aborted) break
          const response = await perform(job)
          if (!response || response.error) break
        }
      }
    } finally {
      clearTimeout(timer)
      if (batch.current === controller) {
        batch.current = null
        setBusy(false)
      }
    }
  }

  return (
    <WorkspaceContext.Provider
      value={{
        session,
        runs,
        busy,
        disconnect,
        connect: (token) => setSession({ id: crypto.randomUUID(), token }),
        execute,
        cancel: () => batch.current?.abort(),
      }}
    >
      {children}
    </WorkspaceContext.Provider>
  )
}

export function ConnectKey({ admin = false }: { admin?: boolean }) {
  const { connect } = useWorkspace()
  return (
    <Card className="dashboard-panel">
      <form
        className="dashboard-connect"
        autoComplete="off"
        onSubmit={(event) => {
          event.preventDefault()
          const value = new FormData(event.currentTarget).get('gateway-key')
          event.currentTarget.reset()
          if (typeof value === 'string' && value.trim()) connect(value.trim())
        }}
      >
        <div>
          <label htmlFor="gateway-key">{admin ? 'Tenant admin API key' : 'Gateway API key'}</label>
          <p id="key-help">
            {admin ? 'Usage requires a tenant admin key. ' : ''}
            The key is held in console memory until you disconnect or reload.
          </p>
        </div>
        <input
          id="gateway-key"
          name="gateway-key"
          type="password"
          required
          maxLength={512}
          autoComplete="off"
          spellCheck={false}
          aria-describedby="key-help"
        />
        <Button type="submit">Connect</Button>
      </form>
    </Card>
  )
}
