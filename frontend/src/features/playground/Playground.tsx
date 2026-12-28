import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import {
  commands,
  getModels,
  modes,
  roles,
  validate,
  type Message,
  type Mode,
  type Submission,
} from '../../api/chat'
import { GatewayError } from '../../api/client'
import { ConnectKey, useWorkspace, type Session } from '../../app/session'
import { Button, Card } from '../../components/ui'
import { RunDetails, Json } from './RunDetails'
import { demoJobs, type LiveScenario } from '../demo/scenarios'

export function Playground() {
  const { session, disconnect, resetCount } = useWorkspace()
  return (
    <>
      <div className="page-title">
        <div>
          <h1>API Playground</h1>
          <p>Send chat requests through the gateway and compare cache behavior.</p>
        </div>
        {session && <Button onClick={disconnect}>Disconnect key</Button>}
      </div>
      {!session && (
        <>
          <p className="mb-3">
            Edit and copy the sample request locally. Connect a gateway key to send it.
          </p>
          <ConnectKey />
          <Link className="button my-4" to="/docs">
            Set up a local gateway and key
          </Link>
        </>
      )}
      <Composer key={resetCount} session={session} />
    </>
  )
}

function Composer({ session }: { session: Session | null }) {
  const { busy, cancel, execute, runs } = useWorkspace()
  const [alias, setAlias] = useState(session ? '' : 'fake-chat')
  const [messages, setMessages] = useState<Message[]>([
    { role: 'user', content: session ? '' : 'How do I start a backup?' },
  ])
  const [mode, setMode] = useState<Mode>('off')
  const [maxTokens, setMaxTokens] = useState('256')
  const [temperature, setTemperature] = useState('0')
  const [topP, setTopP] = useState('1')
  const [notice, setNotice] = useState('')
  const [submitted, setSubmitted] = useState(false)
  const models = useQuery({
    enabled: !!session,
    queryKey: ['models', session?.id],
    queryFn: ({ signal }) => getModels(session!.token, signal),
    staleTime: Infinity,
  })
  const aliases = !session ? ['fake-chat'] : models.isError ? [] : (models.data ?? [])
  const model = alias ? (aliases.includes(alias) ? alias : '') : (aliases[0] ?? '')
  const draft: Submission = {
    mode,
    label: 'Playground request',
    body: {
      model,
      messages,
      max_tokens: Number(maxTokens || NaN),
      temperature: Number(temperature || NaN),
      top_p: Number(topP || NaN),
    },
  }
  const validation = validate(draft, session?.token ?? '')
  const latest = runs.at(-1)
  const exportCommands = () => commands(draft, window.location.origin, session?.token ?? '')

  function updateMessage(index: number, patch: Partial<Message>) {
    setMessages(messages.map((message, i) => (i === index ? { ...message, ...patch } : message)))
  }

  async function copy() {
    if (validation) return
    try {
      await navigator.clipboard.writeText(exportCommands().json)
      setNotice('Request JSON copied.')
    } catch {
      setNotice('Clipboard unavailable. Select and copy the request JSON below.')
    }
  }

  function demo(kind: LiveScenario) {
    setNotice('')
    execute(demoJobs(kind), kind === 'concurrent')
  }

  return (
    <div className="console-stack">
      {session && models.isPending && <p role="status">Loading configured models…</p>}
      {models.isError && (
        <div role="alert">
          <p>
            {models.error instanceof GatewayError && models.error.status
              ? 'Model discovery returned HTTP ' +
                models.error.status +
                (models.error.status === 401
                  ? '. Disconnect and connect with a valid gateway key.'
                  : models.error.status === 403
                    ? '. Check permissions for this key or connect with an authorized key.'
                    : '. Check gateway health and retry model discovery.')
              : 'Configured models are unavailable. Check the local gateway and retry model discovery.'}
          </p>
        </div>
      )}
      {!models.isPending && !models.isError && !aliases.length && (
        <p>No model aliases are available for this key.</p>
      )}
      <div className="console-columns">
        <Card className="console-panel">
          <div className="console-actions">
            <h2>Request</h2>
            {session && (
              <Button disabled={models.isFetching || busy} onClick={() => void models.refetch()}>
                {models.isError ? 'Retry model discovery' : 'Refresh models'}
              </Button>
            )}
          </div>
          <form
            className="console-stack"
            aria-label="Chat request"
            aria-describedby={submitted && validation ? 'chat-validation' : undefined}
            autoComplete="off"
            onSubmit={(event) => {
              event.preventDefault()
              if (!session) return
              if (!validation) {
                setSubmitted(false)
                setNotice('')
                execute([draft])
              } else setSubmitted(true)
            }}
          >
            <div className="console-fields">
              <label>
                Model
                <select
                  value={model}
                  disabled={models.isFetching || !aliases.length}
                  onChange={(event) => setAlias(event.target.value)}
                >
                  {!model && <option value="">Select a model</option>}
                  {aliases.map((name) => (
                    <option key={name}>{name}</option>
                  ))}
                </select>
              </label>
              <label>
                Cache mode
                <select value={mode} onChange={(event) => setMode(event.target.value as Mode)}>
                  {modes.map((value) => (
                    <option key={value}>{value}</option>
                  ))}
                </select>
              </label>
            </div>
            <p>
              Exact and semantic reuse require temperature 0 and tenant permission. Semantic reuse
              also requires an approved FAQ prompt.
            </p>
            {messages.map(({ role, content }, index) => (
              <fieldset key={index} className="console-message">
                <legend>Message {index + 1}</legend>
                <div className="console-actions">
                  <label>
                    Role
                    <select
                      value={role}
                      onChange={(event) =>
                        updateMessage(index, { role: event.target.value as Message['role'] })
                      }
                    >
                      {roles.map((value) => (
                        <option key={value}>{value}</option>
                      ))}
                    </select>
                  </label>
                  {messages.length > 1 && (
                    <Button
                      aria-label={'Remove message ' + (index + 1)}
                      onClick={() => setMessages(messages.filter((_, i) => i !== index))}
                    >
                      Remove
                    </Button>
                  )}
                </div>
                <label>
                  {index === 0 ? 'Prompt' : 'Message text'}
                  <textarea
                    required
                    rows={4}
                    maxLength={32768}
                    value={content}
                    onChange={(event) => updateMessage(index, { content: event.target.value })}
                  />
                </label>
              </fieldset>
            ))}
            <Button
              className="self-start"
              disabled={messages.length >= 64}
              onClick={() => setMessages([...messages, { role: 'user', content: '' }])}
            >
              Add message
            </Button>
            <div className="console-fields">
              <label>
                Max tokens
                <input
                  type="number"
                  required
                  min={1}
                  max={4096}
                  value={maxTokens}
                  onChange={(e) => setMaxTokens(e.target.value)}
                />
              </label>
              <label>
                Temperature
                <input
                  type="number"
                  required
                  min={0}
                  max={2}
                  step="any"
                  value={temperature}
                  onChange={(e) => setTemperature(e.target.value)}
                />
              </label>
              <label>
                Top P
                <input
                  type="number"
                  required
                  min={0}
                  max={1}
                  step="any"
                  value={topP}
                  onChange={(e) => setTopP(e.target.value)}
                />
              </label>
            </div>
            {submitted && validation && (
              <p id="chat-validation" role="alert" className="console-error">
                {validation}
              </p>
            )}
            <div className="console-actions">
              <Button
                className="console-primary"
                type="submit"
                aria-describedby={submitted && validation ? 'chat-validation' : undefined}
                disabled={!session || busy || models.isFetching || !model}
              >
                Send request
              </Button>
              <Button
                disabled={
                  busy ||
                  models.isFetching ||
                  !latest ||
                  !aliases.includes(latest.submission.body.model)
                }
                onClick={() =>
                  latest && execute([{ ...latest.submission, label: 'Identical repeat' }])
                }
              >
                Repeat last request
              </Button>
              {busy && <Button onClick={cancel}>Cancel requests</Button>}
            </div>
          </form>
          {busy && <p role="status">Sending requests…</p>}
          {notice && <p role="status">{notice}</p>}
        </Card>
        <div className="console-stack">
          {session && (
            <Card className="console-panel">
              <h2>Latest result</h2>
              {latest ? (
                <RunDetails run={latest} />
              ) : (
                <p>Send a request to view its response and metadata.</p>
              )}
              <Link className="button self-start" to="/inspector">
                Inspect and compare requests
              </Link>
            </Card>
          )}
          <Card className="console-panel">
            <h2>Request exports</h2>
            {!session && (
              <>
                <code>POST /v1/chat/completions</code>
                <pre>{validation ?? JSON.stringify(draft.body, null, 2)}</pre>
              </>
            )}
            {!validation ? (
              <>
                <Button className="self-start" onClick={() => void copy()}>
                  Copy request JSON
                </Button>
                <Json title="Request JSON" value={draft.body} />
                <Json title="cURL (Bash)" getValue={() => exportCommands().curl} text />
                <Json title="PowerShell" getValue={() => exportCommands().powershell} text />
              </>
            ) : (
              <p>Complete a valid request to generate examples.</p>
            )}
          </Card>
        </div>
      </div>
      {session && (
        <Card className="console-panel">
          <h2>Local demonstrations</h2>
          <p>
            Runs use the deterministic <code>fake-chat</code> alias. Cache results reflect the
            current tenant policy and cache state.
          </p>
          <div className="console-actions">
            <Button
              disabled={busy || models.isFetching || !aliases.includes('fake-chat')}
              onClick={() => demo('exact')}
            >
              Exact miss and repeat
            </Button>
            <Button
              disabled={busy || models.isFetching || !aliases.includes('fake-chat')}
              onClick={() => demo('bypass')}
            >
              Cache off and exact repeat
            </Button>
            <Button
              disabled={busy || models.isFetching || !aliases.includes('fake-chat')}
              onClick={() => demo('concurrent')}
            >
              Three identical requests
            </Button>
            <Button
              disabled={busy || models.isFetching || !aliases.includes('fake-chat')}
              onClick={() => demo('semantic')}
            >
              Approved FAQ pair
            </Button>
          </div>
          <Link className="text-accent underline" to="/docs">
            Demo tenant setup
          </Link>
        </Card>
      )}
    </div>
  )
}
