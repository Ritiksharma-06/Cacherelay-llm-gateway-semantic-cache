import { Link } from 'react-router-dom'
import { Card } from '../../components/ui'

export function ApiDocs() {
  return (
    <>
      <div className="page-title">
        <div>
          <h1>API Documentation</h1>
          <p>Gateway contracts used by the console.</p>
        </div>
      </div>
      <div className="console-stack">
        <Card className="console-panel">
          <h2>Local demo tenant</h2>
          <p>
            From the repository root, start the gateway and provision a new tenant authorized only
            for the deterministic fake model.
          </p>
          <pre>
            {'docker compose up -d gateway\n' +
              'docker compose exec -T gateway python -m app.db.provision --name phase-7a2-demo --admin --exact-ttl-seconds 600 --approve-faq'}
          </pre>
          <p>
            Copy the printed gateway key privately. In a separate terminal, start the console and
            enter the key in the{' '}
            <Link className="text-accent underline" to="/playground">
              API Playground
            </Link>{' '}
            or Overview. Disconnecting clears the in-memory session.
          </p>
          <pre>{'cd frontend\nnpm ci\nnpm run dev'}</pre>
          <p>
            Use the exact repeat demo to prime and read a fresh entry. The three-request demo may
            return coalesced results or exact hits, depending on timing. The FAQ pair needs the
            optional local embedding adapter for semantic hits. Follow the repository README section
            on semantic reuse to configure the pinned adapter.
          </p>
        </Card>
        <Card className="console-panel">
          <h2>Request and response contracts</h2>
          <dl className="console-metrics">
            <div>
              <dt>
                <code>GET /v1/models</code>
              </dt>
              <dd>Lists aliases authorized by the supplied bearer key.</dd>
            </div>
            <div>
              <dt>
                <code>POST /v1/chat/completions</code>
              </dt>
              <dd>
                Accepts a model alias, ordered text messages, and optional max_tokens, temperature,
                top_p and stream=false. Send X-Cache-Mode off, exact or semantic. Responses expose
                X-Request-ID and X-Cache-Status.
              </dd>
            </div>
            <div>
              <dt>
                <code>GET /v1/usage?limit=100</code>
              </dt>
              <dd>
                Admin-only accounting for the authenticated tenant. Match the request UUID to the
                response header.
              </dd>
            </div>
          </dl>
          <p>
            The playground generates equivalent cURL and PowerShell commands for valid drafts with a
            bearer placeholder.
          </p>
        </Card>
      </div>
    </>
  )
}
