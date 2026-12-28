import { expect, test } from '@playwright/test'

const admin = process.env.CACHERELAY_LAB_ADMIN_KEY
const semantic = process.env.CACHERELAY_LAB_SEMANTIC_KEY

test('the live gateway rejects anonymous reads and generation', async ({ request }) => {
  test.skip(!admin, 'Requires the local test gateway.')
  for (const path of ['/v1/models', '/v1/usage?limit=100']) {
    expect((await request.get(path)).status()).toBe(401)
  }
  expect(
    (
      await request.post('/v1/chat/completions', {
        data: {
          model: 'fake-chat',
          messages: [{ role: 'user', content: 'Anonymous smoke test' }],
        },
      })
    ).status(),
  ).toBe(401)
})

test('historical checkpoints and guided lab fit desktop and mobile', async ({ page }, info) => {
  await page.setViewportSize({ width: 1440, height: 980 })
  await page.goto('/benchmarks')
  await expect(page.getByRole('heading', { name: 'Selected checkpoint' })).toBeVisible()
  await expect(page.getByRole('table', { name: 'Benchmark comparison' })).toBeVisible()
  await page.screenshot({ path: info.outputPath('benchmarks-desktop.png'), fullPage: true })
  await page.setViewportSize({ width: 390, height: 844 })
  await page.getByRole('button', { name: 'Switch to light theme' }).click()
  await page.getByLabel('Workload').selectOption('quota')
  await expect(page.getByText(/Expected HTTP 429 10/)).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
  await page.screenshot({ path: info.outputPath('benchmarks-mobile.png'), fullPage: true })
  await page.goto('/demo')
  await expect(page.getByRole('heading', { name: /historical demonstration/ })).toBeVisible()
  await expect(page.getByRole('heading', { name: /conceptual demonstration/ })).toBeVisible()
  await page.getByRole('link', { name: 'Inspect historical quota checkpoints' }).click()
  await expect(page.getByLabel('Workload')).toHaveValue('quota')
})

test('lab rejects newly discovered fallback aliases before submitting chat', async ({ page }) => {
  test.skip(process.env.VITE_ENABLE_LOCAL_DEMOS !== '1', 'Enable the local lab.')
  let mixed = false
  let mixedChecks = 0
  await page.route('**/v1/models', (route) => {
    if (mixed) mixedChecks++
    const aliases = mixed ? ['fake-chat', 'openai-chat'] : ['fake-chat']
    return route.fulfill({
      json: { object: 'list', data: aliases.map((id) => ({ object: 'model', id })) },
    })
  })
  let submitted = 0
  await page.route('**/v1/chat/completions', (route) => {
    submitted++
    return route.abort()
  })
  await page.goto('/demo')
  await page.getByLabel('Gateway API key').fill('fixture-key')
  await page.getByRole('button', { name: 'Connect', exact: true }).click()
  const start = page.getByRole('button', { name: 'Start exact cache miss and hit' })
  await expect(start).toBeEnabled()
  mixed = true
  await start.click()
  await expect(page.getByRole('alert')).toHaveText(
    'Lab requires a key authorized only for fake-chat.',
  )
  expect(mixedChecks).toBe(1)
  expect(submitted).toBe(0)
})

test('live bounded lab records cache outcomes, pricing and cancellation', async ({
  page,
  request: api,
}, info) => {
  test.setTimeout(60_000)
  test.skip(
    !admin || process.env.VITE_ENABLE_LOCAL_DEMOS !== '1',
    'Enable the local-only lab and supply an isolated tenant admin key.',
  )
  await page.setViewportSize({ width: 1440, height: 980 })
  await page.goto('/demo')
  let sent = 0
  const isChat = (url: string) => url.endsWith('/v1/chat/completions')
  page.on('request', (request) => {
    if (isChat(request.url())) sent++
  })
  await page.getByLabel('Gateway API key').fill(admin!)
  await page.getByRole('button', { name: 'Connect', exact: true }).click()
  const latency = page.getByRole('button', { name: 'Start cached versus uncached latency' })
  await expect(latency).toBeEnabled()
  expect(sent).toBe(0)
  await latency.click()
  await expect(
    page.getByText(
      /3 of 3 responses resolved.*1 BYPASS.*1 MISS.*1 EXACT_HIT.*Expected sequence observed/,
    ),
  ).toBeVisible()
  expect(sent).toBe(3)
  await page.getByRole('button', { name: 'Start single-flight' }).click()
  await expect(
    page.getByText(/3 of 3 responses resolved.*2 COALESCED.*Expected sequence observed/),
  ).toBeVisible()
  expect(sent).toBe(6)
  await page.screenshot({ path: info.outputPath('lab-desktop.png'), fullPage: true })

  const request = page.waitForRequest((request) => isChat(request.url()))
  await page.getByRole('button', { name: 'Start exact cache miss and hit' }).click()
  await request
  await page.getByRole('button', { name: 'Cancel active run' }).click()
  await expect(page.getByText(/1 of 2 responses resolved.*Cancelled in browser/)).toBeVisible()
  expect(sent).toBe(7)

  await page.getByRole('link', { name: 'Cache Analytics' }).click()
  await expect(page.getByText('Coalesced requests', { exact: true }).locator('..')).toContainText(
    '2',
    { timeout: 15_000 },
  )
  await expect(page.getByText('Exact hits', { exact: true }).first().locator('..')).toContainText(
    '1',
  )
  await page.screenshot({ path: info.outputPath('cache-desktop.png'), fullPage: true })

  const usage = '**/v1/usage?limit=100'
  const raw = await api.get('/v1/usage?limit=100', {
    headers: { Authorization: 'Bearer ' + admin },
  })
  expect(raw.status()).toBe(200)
  const body = await raw.json()
  const chats = body.requests.filter(
    (row: { route: string; status: number }) => row.route === 'chat' && row.status === 200,
  )
  expect(chats.map((row: { cache_outcome: string }) => row.cache_outcome).sort()).toEqual([
    'BYPASS',
    'COALESCED',
    'COALESCED',
    'EXACT_HIT',
    'MISS',
    'MISS',
  ])
  const generations = chats.flatMap((row: { attempts: { kind: string }[] }) =>
    row.attempts.filter(({ kind }) => kind === 'generation'),
  )
  expect(generations).toHaveLength(3)
  expect(
    generations.every(
      (attempt: { provider: string; status: string; retry: boolean; fallback: boolean }) =>
        attempt.provider === 'fake' &&
        attempt.status === 'success' &&
        !attempt.retry &&
        !attempt.fallback,
    ),
  ).toBe(true)
  await expect(page.getByText('Cache hit rate', { exact: true }).locator('..')).toContainText(
    '33.333%',
  )
  const otherKey = process.env.CACHERELAY_SMOKE_ADMIN_KEY
  if (otherKey) {
    const other = await api.get('/v1/usage?limit=100', {
      headers: { Authorization: 'Bearer ' + otherKey },
    })
    expect(other.status()).toBe(200)
    expect(
      (await other.json()).requests.some((row: { route: string }) => row.route === 'chat'),
    ).toBe(false)
  }
  const refresh = page.getByRole('button', { name: 'Refresh accounting' })
  const outage = (route: import('@playwright/test').Route) => route.fulfill({ status: 503 })
  await page.route(usage, outage)
  await refresh.click()
  await expect(page.getByText(/Stale data/)).toBeVisible()
  await page.unroute(usage, outage)
  await refresh.click()
  await expect(page.getByText(/Stale data/)).toHaveCount(0)

  await page.getByRole('link', { name: 'Provider Health' }).click()
  await expect(page.getByRole('table', { name: 'Observed generation by provider' })).toBeVisible()
  await page.screenshot({ path: info.outputPath('providers-desktop.png'), fullPage: true })
  await page.getByRole('link', { name: 'Usage & Cost' }).click()
  await expect(page.getByRole('table', { name: 'Attempt accounting' })).toBeVisible()
  if (process.env.CACHERELAY_LAB_CHECK_PRICING === '1') {
    await expect(page.getByText('Known estimated spend').locator('..')).toContainText('$0.000015')
  }
  await page.setViewportSize({ width: 390, height: 844 })
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
  await page.screenshot({ path: info.outputPath('usage-mobile.png'), fullPage: true })
  if (otherKey) {
    await page.getByRole('button', { name: 'Disconnect key' }).click()
    await expect(page.getByRole('table', { name: 'Attempt accounting' })).toHaveCount(0)
    await page.getByLabel('Tenant admin API key').fill(otherKey)
    await page.getByRole('button', { name: 'Connect', exact: true }).click()
    await expect(page.getByText('No recorded chat requests for this selection.')).toBeVisible()
    await expect(page.getByRole('table', { name: 'Attempt accounting' })).toHaveCount(0)
  }
})

test('live lab observes approved FAQ similarity on a fresh tenant', async ({ page }) => {
  test.skip(
    !semantic || process.env.VITE_ENABLE_LOCAL_DEMOS !== '1',
    'Enable local embeddings and provision a fresh FAQ-approved tenant.',
  )
  await page.goto('/demo')
  await page.getByLabel('Gateway API key').fill(semantic!)
  await page.getByRole('button', { name: 'Connect', exact: true }).click()
  await page.getByRole('button', { name: 'Start semantic similarity' }).click()
  await expect(
    page.getByText(/2 of 2 responses resolved.*1 MISS.*1 SEMANTIC_HIT.*Expected sequence observed/),
  ).toBeVisible()
})
