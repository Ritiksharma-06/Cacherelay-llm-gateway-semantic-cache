import { expect, test, type Page } from '@playwright/test'

const adminKey = process.env.CACHERELAY_SMOKE_ADMIN_KEY
const usagePath = '**/v1/usage?limit=100'

function metric(page: Page, label: string) {
  return page
    .locator('.dashboard-stat')
    .filter({
      has: page.getByText(label, { exact: true }),
    })
    .locator('dd')
}

const fixture = () => {
  const now = Date.now()
  return {
    start: new Date(now - 86_400_000).toISOString(),
    end: new Date(now).toISOString(),
    request_count: 1,
    next_cursor: null,
    requests: [
      {
        request_id: 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa',
        created_at: new Date(now - 1000).toISOString(),
        route: 'chat',
        route_alias: 'fake-chat',
        provider: 'fake',
        model: 'fake-v1',
        status: 200,
        latency_ms: 12,
        cache_outcome: 'MISS',
        attempts: [],
      },
    ],
  }
}

test('populated dashboard is responsive and exposes chart data from the keyboard', async ({
  page,
}) => {
  await page.route('**/health/live', (route) => route.fulfill({ json: { status: 'alive' } }))
  await page.route('**/health/ready', (route) =>
    route.fulfill({
      json: { status: 'ready', checks: { redis: 'up', postgres: 'up' } },
    }),
  )
  await page.route(usagePath, (route) => route.fulfill({ json: fixture() }))
  await page.goto('/')
  await page.getByRole('link', { name: 'Connect to Gateway', exact: true }).click()
  await page.getByLabel('Tenant admin API key').fill('browser-fixture')
  await page.getByRole('button', { name: 'Connect', exact: true }).click()
  await expect(metric(page, 'Total requests')).toHaveText('1')
  const chart = page.getByText('View request traffic data')
  await chart.focus()
  await page.keyboard.press('Enter')
  await expect(chart.locator('..')).toHaveAttribute('open', '')
  for (const width of [320, 390, 768, 1024, 1440]) {
    await page.setViewportSize({ width, height: 850 })
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(
      width,
    )
  }
  await page.getByRole('button', { name: 'Switch to light theme' }).click()
  await expect(metric(page, 'P95 latency')).toHaveText('12 ms')
})

test('live fake-provider traffic updates overview and recovers from a failed read', async ({
  page,
  request,
}, info) => {
  test.skip(!adminKey, 'Provide a disposable tenant admin key for live verification.')
  await page.setViewportSize({ width: 1440, height: 1000 })
  await page.goto('/')
  await page.getByRole('link', { name: 'Connect to Gateway', exact: true }).click()
  await expect(page.getByText('Ready', { exact: true })).toBeVisible()
  await page.getByLabel('Tenant admin API key').fill(adminKey!)
  await page.getByRole('button', { name: 'Connect', exact: true }).click()
  await expect(metric(page, 'Total requests')).toHaveText('0')

  const data = {
    model: 'fake-chat',
    messages: [{ role: 'user', content: 'Phase 7A.1 controlled dashboard sample' }],
    temperature: 0,
  }
  for (const outcome of ['MISS', 'EXACT_HIT']) {
    const response = await request.post('/v1/chat/completions', {
      headers: { Authorization: 'Bearer ' + adminKey, 'X-Cache-Mode': 'exact' },
      data,
    })
    expect(response.status()).toBe(200)
    expect(response.headers()['x-cache-status']).toBe(outcome)
  }
  const refresh = page.getByRole('button', { name: 'Refresh', exact: true })
  await expect(async () => {
    await refresh.click()
    await expect(metric(page, 'Total requests')).toHaveText('2', { timeout: 700 })
  }).toPass({ timeout: 8000, intervals: [500, 1000] })
  for (const [label, value] of [
    ['Cache hit rate', '50%'],
    ['Exact cache hits', '1'],
    ['Cache misses', '1'],
    ['Recorded generation attempts', '1'],
    ['Estimated cost savings', 'Unavailable'],
  ])
    await expect(metric(page, label!)).toHaveText(value!)
  await page.getByRole('heading', { name: 'Tenant activity' }).scrollIntoViewIfNeeded()
  await page.screenshot({ path: info.outputPath('desktop.png'), fullPage: true })

  await page.setViewportSize({ width: 390, height: 844 })
  await expect(metric(page, 'Total requests')).toHaveText('2')
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
  await page.screenshot({ path: info.outputPath('mobile.png'), fullPage: true })

  await page.route(usagePath, (route) => route.abort())
  await refresh.click()
  await expect(page.getByText(/Stale data/)).toBeVisible()
  await expect(metric(page, 'Total requests')).toHaveText('2')
  await page.unroute(usagePath)
  await refresh.click()
  await expect(page.getByText(/Stale data/)).toHaveCount(0)
  await expect(metric(page, 'Total requests')).toHaveText('2')
})

test('console remains navigable with a closed gateway target', async ({ page }, info) => {
  test.skip(
    process.env.CACHERELAY_SMOKE_OFFLINE !== '1',
    'Run against a closed loopback GATEWAY_PORT.',
  )
  await page.goto('/')
  await page.getByRole('link', { name: 'Connect to Gateway', exact: true }).click()
  await expect(page.getByText('Health unavailable', { exact: true })).toBeVisible()
  await expect(page.getByText('Unknown', { exact: true })).toHaveCount(3)
  await page.getByLabel('Tenant admin API key').fill('offline-smoke')
  await page.getByRole('button', { name: 'Connect', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('Tenant activity is unavailable')
  await page.screenshot({ path: info.outputPath('offline.png'), fullPage: true })
  await page.getByRole('navigation').getByRole('link', { name: 'Request Inspector' }).click()
  await expect(page.getByRole('heading', { name: 'Request Inspector' })).toBeVisible()
})
