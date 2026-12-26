import type { FullConfig } from '@playwright/test'
import { createServer } from 'vite'

// Own the server directly so teardown does not depend on killing an npm process tree.
export default async function setup(config: FullConfig) {
  const address = new URL(config.projects[0]!.use.baseURL!)
  const server = await createServer({
    server: { host: address.hostname, port: Number(address.port), strictPort: true },
  })
  await server.listen()
  return () => server.close()
}
