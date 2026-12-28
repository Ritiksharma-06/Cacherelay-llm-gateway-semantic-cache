import { QueryClient } from '@tanstack/react-query'

export function createQueryClient() {
  return new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 15_000,
        retry: false,
        // Loopback may still work when the browser reports no internet.
        networkMode: 'always',
      },
      mutations: { retry: false },
    },
  })
}
