import { createRequire } from 'node:module'
import { expect, test, type Page } from '@playwright/test'

declare global {
  interface Window {
    axe: typeof import('axe-core')
  }
}

const axeScript = createRequire(import.meta.url).resolve('axe-core/axe.min.js')
const requestId = 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa'
const usagePath = '**/v1/usage?limit=100'
const pages = [
  ['Overview', 'Recent request activity'],
  ['API Playground', 'Latest result'],
  ['Request Inspector', 'Request records'],
  ['Architecture Explorer', 'Client'],
  ['Cache Analytics', 'Cache diagnostics'],
  ['Provider Health', 'Observed generation by provider'],
  ['Usage & Cost', 'Attempt accounting'],
  ['Benchmark Explorer', 'Compare runs'],
  ['Demo Lab', /historical demonstration/],
  ['API Documentation', /send your first request/],
] as const

async function mockGateway(page: Page, status = () => 200) {
  const stamp = '2026-12-26T01:00:00Z'
  await page.route('**/health/live', (route) => route.fulfill({ json: { status: 'alive' } }))
  await page.route('**/health/ready', (route) =>
    route.fulfill({ json: { status: 'ready', checks: { redis: 'up', postgres: 'up' } } }),
  )
  await page.route('**/v1/models', (route) =>
    route.fulfill({ json: { object: 'list', data: [{ object: 'model', id: 'fake-chat' }] } }),
  )
  await page.route(usagePath, (route) =>
    route.fulfill({
      status: status(),
      json: {
        start: '2026-12-26T00:00:00Z',
        end: '2026-12-26T01:01:00Z',
        next_cursor: null,
        request_count: 1,
        requests: [
          {
            request_id: requestId,
            route: 'chat',
            route_alias: 'fake-chat',
            provider: 'fake',
            model: 'fake-v1',
            created_at: stamp,
            status: 200,
            cache_outcome: 'MISS',
            latency_ms: 10,
            attempts: [
              {
                kind: 'generation',
                started_at: stamp,
                provider: 'fake',
                model: 'fake-v1',
                status: 'success',
                latency_ms: 8,
                tokens_in: null,
                tokens_out: null,
                estimated_usd: null,
              },
            ],
          },
        ],
      },
    }),
  )
}

async function checkAccessibility(page: Page) {
  const violations = await page.evaluate(async () => {
    const results = await window.axe.run({
      runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'] },
    })
    return results.violations.map(({ id, nodes }) => ({
      id,
      nodes: nodes.map(({ target, failureSummary }) => ({ target, failureSummary })),
    }))
  })
  expect(violations).toEqual([])
}

test.describe.configure({ mode: 'parallel' })

for (const width of [360, 390, 768, 1024, 1440, 1920]) {
  for (const theme of ['dark', 'light']) {
    test(`all console pages at ${width}px in ${theme} theme`, async ({ page }, info) => {
      test.setTimeout(90_000)
      await page.setViewportSize({ width, height: 950 })
      await page.emulateMedia({ reducedMotion: 'reduce' })
      await page.addInitScript((theme) => localStorage.setItem('cacherelay.theme', theme), theme)
      await mockGateway(page)
      await page.goto('/')
      await page.getByRole('link', { name: 'Connect to Gateway', exact: true }).click()
      if (width === 390 || width === 1440) await page.addScriptTag({ path: axeScript })
      await expect(page.locator('html')).toHaveAttribute('data-theme', theme)
      await page.getByLabel('Tenant admin API key').fill('fixture-key')
      await page.getByRole('button', { name: 'Connect', exact: true }).click()

      for (const [title, content] of pages) {
        if (title !== 'Overview') {
          if (width < 1024) await page.getByRole('button', { name: 'Open navigation' }).click()
          await page.getByRole('navigation').getByRole('link', { name: title, exact: true }).click()
          await expect(page.getByRole('main')).toBeFocused()
        }
        await expect(page.getByRole('heading', { level: 1 })).toHaveText(title)
        if (title === 'Request Inspector') {
          await page.getByRole('button', { name: 'Refresh server accounting' }).click()
          await page.getByText('fake-chat · 200 · MISS', { exact: true }).click()
          await expect(page.getByText(requestId, { exact: true })).toBeVisible()
        }
        if (title === 'Benchmark Explorer') {
          const comparison = page.getByRole('region', { name: 'Benchmark comparison' })
          const next = comparison.getByRole('button').nth(1)
          await next.press('Enter')
          await expect(next).toHaveAttribute('aria-pressed', 'true')
          expect(
            await comparison.evaluate((element) => element.scrollHeight > element.clientHeight),
          ).toBe(true)
        }
        await expect(page.getByRole('heading', { name: content, exact: true })).toBeVisible()
        await page.evaluate(() => document.fonts.ready)
        expect(await page.evaluate(() => document.documentElement.scrollWidth), title).toBe(width)
        if (width === 390 || width === 1440) {
          await checkAccessibility(page)
          await page.screenshot({
            path: info.outputPath(title.replaceAll(/[^\w]+/g, '-') + '.png'),
            fullPage: true,
          })
        }
      }
    })
  }
}

test('keyboard access to content, chart data and mobile navigation', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 850 })
  await mockGateway(page)
  await page.goto('/')
  await page.keyboard.press('Tab')
  const skip = page.getByRole('link', { name: 'Skip to content' })
  await expect(skip).toBeFocused()
  await page.keyboard.press('Enter')
  const main = page.getByRole('main')
  await expect(main).toBeFocused()
  const menu = page.getByRole('button', { name: 'Open navigation' })
  await menu.press('Enter')
  await expect(page.getByRole('button', { name: 'Close navigation' })).toBeFocused()
  await page.keyboard.press('Escape')
  await expect(menu).toBeFocused()
  await page.getByRole('link', { name: 'Connect to Gateway', exact: true }).click()

  await page.getByLabel('Tenant admin API key').fill('fixture-key')
  await page.getByRole('button', { name: 'Connect', exact: true }).press('Enter')
  const tokenData = page.getByText('View token usage data', { exact: true })
  await expect(page.getByText('No measured values in this time range.')).toBeVisible()
  await tokenData.press('Enter')
  await expect(tokenData.locator('..')).toContainText('Input Unavailable')

  const table = page.getByRole('region', { name: 'Recent request activity' })
  await table.press('ArrowRight')
  await expect.poll(() => table.evaluate((element) => element.scrollLeft)).toBeGreaterThan(0)
  expect(await page.evaluate(() => Object.keys(localStorage))).toEqual([])
  expect(await page.evaluate(() => Object.keys(sessionStorage))).toEqual([])
})

test('manual refresh keeps revoked accounting hidden through outage and recovers', async ({
  page,
}) => {
  let status = 200
  await mockGateway(page, () => status)
  await page.goto('/')
  await page.getByRole('link', { name: 'Connect to Gateway', exact: true }).click()
  await page.getByLabel('Tenant admin API key').fill('fixture-key')
  await page.getByRole('button', { name: 'Connect', exact: true }).click()
  const record = page.getByText(requestId, { exact: true })
  const refresh = page.getByRole('button', { name: 'Refresh', exact: true })
  await expect(record).toBeVisible()
  status = 403
  await refresh.click()
  await expect(page.getByRole('alert')).toContainText('requires a tenant admin key')
  await expect(record).toHaveCount(0)
  status = 503
  await refresh.click()
  await expect(page.getByRole('alert')).toContainText('Could not recheck access')
  await expect(record).toHaveCount(0)
  status = 200
  await refresh.click()
  await expect(record).toBeVisible()
})

test('Playground links keyboard submission to actionable validation', async ({ page }) => {
  await mockGateway(page)
  let submitted = 0
  await page.route('**/v1/chat/completions', (route) => {
    submitted++
    return route.abort()
  })
  await page.goto('/playground')
  await page.getByLabel('Gateway API key').fill('fixture-key')
  await page.getByRole('button', { name: 'Connect', exact: true }).press('Enter')
  await page.getByLabel('Prompt').fill('Local browser validation example')
  const topP = page.getByLabel('Top P')
  await topP.fill('0')
  const send = page.getByRole('button', { name: 'Send request' })
  await send.press('Enter')
  await expect(page.getByRole('alert')).toContainText('top P greater than 0')
  await expect(send).toHaveAccessibleDescription(/top P greater than 0/)
  expect(submitted).toBe(0)
  await topP.fill('1')
  await expect(page.getByRole('alert')).toHaveCount(0)
})
