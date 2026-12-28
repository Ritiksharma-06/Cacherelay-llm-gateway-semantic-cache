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
          <h2>1. Start the gateway and provision a development key</h2>
          <p>
            From the repository root, start the gateway and provision a new tenant authorized only
            for the deterministic fake model.
          </p>
          <pre>
            {'docker compose up -d gateway\n' +
              'docker compose exec -T gateway python -m app.db.provision --name console-demo --admin --exact-ttl-seconds 600 --approve-faq'}
          </pre>
          <p>
            Use a disposable tenant with the deterministic fake provider. Keep the printed key
            private.
          </p>
        </Card>
        <Card className="console-panel">
          <h2>2. Connect and send your first request</h2>
          <pre>{'cd frontend\nnpm ci\nnpm run dev'}</pre>
          <p>
            Run these commands in a second terminal and open the Vite URL. The console forwards
            supported requests to the gateway on port 8000 by default. Enter the key in{' '}
            <Link className="text-accent underline" to="/playground">
              API Playground
            </Link>{' '}
            and select <strong>Connect</strong>. Choose <code>fake-chat</code>, enter a sample
            prompt, and select <strong>Send request</strong>. Disconnecting clears the key and
            request history.
          </p>
        </Card>
        <Card className="console-panel">
          <h2>3. Observe caching and single-flight</h2>
          <p>
            Run <strong>Exact miss and repeat</strong> to populate the cache and read the entry
            back. Run <strong>Three identical requests</strong> to observe followers joining an
            in-flight generation. A request that arrives after publication can return an exact hit
            instead. The <strong>Approved FAQ pair</strong> needs the optional local embedding
            adapter documented in the repository README.
          </p>
          <div className="console-actions">
            <Link className="button" to="/inspector">
              Inspect live requests
            </Link>
            <Link className="button" to="/architecture">
              Explore conceptual request paths
            </Link>
            <Link className="button" to="/benchmarks">
              View historical benchmarks
            </Link>
          </div>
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
