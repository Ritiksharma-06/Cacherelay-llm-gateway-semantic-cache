import { readFile } from 'node:fs/promises'
import type { FullConfig } from '@playwright/test'
import { createServer, preview } from 'vite'

// Own the server directly so teardown does not depend on killing an npm process tree.
export default async function setup(config: FullConfig) {
  const address = new URL(config.projects[0]!.use.baseURL!)
  if (process.env.CACHERELAY_PUBLIC_TEST === '1') {
    const rules = (await readFile('dist/_headers', 'utf8')).trim().split(/\r?\n\s*\r?\n/)
    const server = await preview({
      configFile: false,
      plugins: [
        {
          name: 'pages-static-headers',
          configurePreviewServer({ middlewares }) {
            middlewares.use((request, response, next) => {
              const path = new URL(request.url ?? '/', address).pathname
              for (const rule of rules) {
                const [pattern, ...headers] = rule.split(/\r?\n/)
                if (pattern !== '/*' && !(pattern === '/assets/*' && path.startsWith('/assets/')))
                  continue
                for (const header of headers) {
                  const colon = header.indexOf(':')
                  response.setHeader(header.slice(0, colon).trim(), header.slice(colon + 1).trim())
                }
              }
              next()
            })
          },
        },
      ],
      preview: { host: address.hostname, port: Number(address.port), strictPort: true },
    })
    return () =>
      new Promise<void>((resolve, reject) => {
        server.httpServer.close((error) => (error ? reject(error) : resolve()))
      })
  }
  const server = await createServer({
    server: { host: address.hostname, port: Number(address.port), strictPort: true },
  })
  await server.listen()
  return () => server.close()
}
