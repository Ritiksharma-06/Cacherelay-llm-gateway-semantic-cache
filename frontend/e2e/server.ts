import type { FullConfig } from '@playwright/test'
import { createServer, preview } from 'vite'

// Own the server directly so teardown does not depend on killing an npm process tree.
export default async function setup(config: FullConfig) {
  const address = new URL(config.projects[0]!.use.baseURL!)
  if (process.env.CACHERELAY_PUBLIC_TEST === '1') {
    const server = await preview({
      configFile: false,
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
