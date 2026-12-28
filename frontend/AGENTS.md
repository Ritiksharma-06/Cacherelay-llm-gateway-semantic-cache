# Frontend instructions

Follow the root AGENTS.md and read docs/FRONTEND_PLAN.md, FRONTEND_DESIGN.md and FRONTEND_STATUS.md before changing a feature. Verify FastAPI handlers, schemas and permission checks against the current checkout. Keep future milestone work out of the current scope.

- From frontend run npm ci, then npm run dev. Use npm.cmd in PowerShell when script execution is restricted. Keep the npm lockfile. Add packages only for a current use.
- Use strict TypeScript, functional React, semantic HTML, local UI primitives, shared color tokens and feature folders. Centralize same-origin transport and validate JSON at the boundary. Forward abort signals, bound timeouts and avoid mutation retries.
- No privileged client configuration, tenant overrides, prompt logging, credential persistence, internal telemetry proxies or synthetic operational values. Label source and unknowns. Clear tenant data on identity change.
- Run npm run typecheck, npm run lint, npm run format:check, npm test and npm run build. Run npm run test:e2e for shell and workflow changes with Playwright Chromium or installed Chrome. Exercise keyboard navigation, mobile layout, both themes, empty/error/loading states and contract failures. Keep mocks in tests. No paid calls.
- Update docs/FRONTEND_STATUS.md with observed results and limitations, and docs/DEVELOPMENT_STATUS.md after verified milestones. Do not commit or start the next milestone automatically.
