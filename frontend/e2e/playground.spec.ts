import { expect, test } from '@playwright/test'

const key = process.env.CACHERELAY_PLAYGROUND_ADMIN_KEY
const semanticKey = process.env.CACHERELAY_PLAYGROUND_SEMANTIC_KEY
const memberKey = process.env.CACHERELAY_PLAYGROUND_MEMBER_KEY

test('live FAQ reuse and coalescing on the optional local embedding gateway', async ({
  page,
  request,
}) => {
  test.skip(!semanticKey, 'Start the local embedding gateway with a delayed fake provider.')
  await page.goto('/playground')
  await page.getByLabel('Gateway API key').fill(semanticKey!)
  await page.getByRole('button', { name: 'Connect', exact: true }).click()
  const outcomes: string[] = []
  page.on('response', (response) => {
    if (response.url().endsWith('/v1/chat/completions'))
      outcomes.push(response.headers()['x-cache-status']!)
  })
  await page.getByRole('button', { name: 'Approved FAQ pair' }).click()
  await expect(page.getByRole('heading', { name: 'FAQ paraphrase' })).toBeVisible()
  expect(outcomes).toEqual(['MISS', 'SEMANTIC_HIT'])
  outcomes.length = 0
  await page.getByRole('button', { name: 'Three identical requests' }).click()
  await expect.poll(() => outcomes.length).toBe(3)
  expect(outcomes.sort()).toEqual(['COALESCED', 'COALESCED', 'MISS'])
  await page.getByLabel('Prompt').fill('Cancel this delayed fake-provider request.')
  const sent = page.waitForRequest((request) => request.url().endsWith('/v1/chat/completions'))
  await page.getByRole('button', { name: 'Send request' }).click()
  await sent
  await page.getByRole('button', { name: 'Cancel requests' }).click()
  await expect(page.getByText('Cancelled in browser')).toBeVisible()
  await expect
    .poll(async () => {
      const usage = await request.get('/v1/usage?limit=100', {
        headers: { Authorization: 'Bearer ' + semanticKey },
      })
      if (!usage.ok()) return []
      const body = await usage.json()
      return body.requests
        .filter((row: { route: string; status: number }) => row.route === 'chat')
        .map((row: { status: number }) => row.status)
    })
    .toContain(499)
})

test('live member key can chat but cannot use unapproved semantic caching or read accounting', async ({
  page,
}) => {
  test.skip(!memberKey, 'Provision a non-admin key without FAQ approval.')
  await page.goto('/playground')
  await page.getByLabel('Gateway API key').fill(memberKey!)
  await page.getByRole('button', { name: 'Connect', exact: true }).click()
  await expect(page.getByRole('option', { name: 'fake-chat' })).toBeAttached()
  await page.getByLabel('Prompt').fill('How do I start a backup?')
  await page.getByLabel('Cache mode').selectOption('semantic')
  await page.getByRole('button', { name: 'Send request' }).click()
  await expect(page.getByText(/^permission_error/)).toBeVisible()
  await page.getByLabel('Cache mode').selectOption('off')
  await page.getByRole('button', { name: 'Send request' }).click()
  await expect(page.getByText('200', { exact: true })).toBeVisible()
  await page.getByText('cURL (Bash)', { exact: true }).click()
  await expect(page.getByLabel('cURL (Bash)')).toContainText('YOUR_GATEWAY_API_KEY')
  expect((await page.getByLabel('cURL (Bash)').textContent())?.includes(memberKey!)).toBe(false)
  await page.getByRole('link', { name: 'Inspect and compare requests' }).click()
  await page.getByRole('button', { name: 'Refresh server accounting' }).click()
  await expect(page.getByRole('alert')).toContainText('requires a valid tenant admin key')
  await page.getByRole('button', { name: 'Disconnect key' }).click()
  await expect(page.getByRole('region', { name: 'Request comparison' })).toHaveCount(0)
})

test('live playground runs through exact cache, accounting and the overview', async ({
  page,
  request,
}, info) => {
  test.skip(!key, 'Provision a fresh fake-only playground admin tenant.')
  await page.setViewportSize({ width: 1440, height: 1000 })
  await page.goto('/playground')
  await page.getByLabel('Gateway API key').fill('invalid-test-key')
  await page.getByRole('button', { name: 'Connect', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('HTTP 401')
  await expect(page.getByRole('button', { name: 'Disconnect key' })).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Send request' })).toBeDisabled()
  await page.getByLabel('Gateway API key').fill(key!)
  await page.getByRole('button', { name: 'Connect', exact: true }).click()
  await expect(page.getByRole('option', { name: 'fake-chat' })).toBeAttached()

  const rejected = await request.post('/v1/chat/completions', {
    headers: { Authorization: 'Bearer ' + key },
    data: { model: 'fake-chat', messages: [{ role: 'user', content: 'test' }], unsupported: true },
  })
  expect(rejected.status()).toBe(400)
  expect((await rejected.json()).error.code).toBe('invalid_request')

  await page.getByLabel('Prompt').fill('Explain request coalescing in one sentence.')
  const [off] = await Promise.all([
    page.waitForResponse((response) => response.url().endsWith('/v1/chat/completions')),
    page.getByRole('button', { name: 'Send request' }).click(),
  ])
  expect(off.status()).toBe(200)
  expect(off.headers()['x-cache-status']).toBe('BYPASS')
  await expect(page.getByText('BYPASS', { exact: true })).toBeVisible()

  const outcomes: string[] = []
  page.on('response', (response) => {
    if (
      response.request().headers()['x-cache-mode'] === 'exact' &&
      response.url().endsWith('/v1/chat/completions')
    )
      outcomes.push(response.headers()['x-cache-status']!)
  })
  await page.getByRole('button', { name: 'Exact miss and repeat' }).click()
  await expect(page.getByRole('heading', { name: 'Exact repeat' })).toBeVisible()
  await expect.poll(() => outcomes).toEqual(['MISS', 'EXACT_HIT'])
  await page.screenshot({ path: info.outputPath('playground-desktop.png'), fullPage: true })
  await page.getByRole('link', { name: 'Inspect and compare requests' }).click()
  await expect(page.getByRole('region', { name: 'Request comparison' })).toContainText('EXACT_HIT')
  const attempts = page.getByRole('row').filter({ hasText: 'Recorded generation attempts' })
  await expect
    .poll(async () => {
      await page.getByRole('button', { name: 'Refresh server accounting' }).click()
      await expect(page.getByRole('button', { name: 'Refresh server accounting' })).toBeEnabled()
      return attempts.locator('td').allTextContents()
    })
    .toEqual(['1', '0'])
  await expect(page.getByRole('row').filter({ hasText: 'Server processing' })).toContainText('ms')
  await page.screenshot({ path: info.outputPath('inspector-desktop.png'), fullPage: true })
  const baseline = page.getByRole('combobox', { name: 'Baseline', exact: true })
  const comparison = page.getByRole('combobox', { name: 'Comparison', exact: true })
  const before = await baseline.inputValue()
  const after = await comparison.inputValue()
  await baseline.selectOption(after)
  await expect(comparison).toHaveValue(before)
  await expect(attempts.locator('td')).toHaveText(['0', '1'])
  const usagePath = '**/v1/usage?limit=100'
  await page.route(usagePath, (route) => route.abort())
  await page.getByRole('button', { name: 'Refresh server accounting' }).click()
  await expect(page.getByRole('alert')).toContainText('last successful response')
  await expect(attempts.locator('td')).toHaveText(['0', '1'])
  await page.unroute(usagePath)
  await page.getByRole('button', { name: 'Refresh server accounting' }).click()
  await expect(page.getByRole('alert')).toHaveCount(0)
  await page.setViewportSize({ width: 320, height: 900 })
  await expect
    .poll(() => page.evaluate(() => document.documentElement.scrollWidth))
    .toBeLessThanOrEqual(320)
  await page.setViewportSize({ width: 1440, height: 1000 })
  await page.getByRole('navigation').getByRole('link', { name: 'Overview' }).click()
  const recent = page.getByRole('region', { name: 'Recent request activity' })
  for (const result of ['BYPASS', 'MISS', 'EXACT_HIT'])
    await expect(recent.getByText(result, { exact: true }).first()).toBeVisible()
})

test('console workflows fit phone layouts and architecture is keyboard accessible', async ({
  page,
}, info) => {
  for (const width of [320, 390, 768, 1024, 1440]) {
    await page.setViewportSize({ width, height: 900 })
    await page.goto('/architecture')
    await page.getByLabel('Conceptual scenario').selectOption({ label: 'Provider failover' })
    await page
      .getByRole('list', { name: 'Conceptual request path' })
      .getByRole('button', { name: 'Retry and failover' })
      .press('Enter')
    await expect(page.getByRole('heading', { name: 'Retry and failover' })).toBeVisible()
    if (width === 390 || width === 1440)
      await page.screenshot({
        path: info.outputPath('architecture-' + width + '.png'),
        fullPage: true,
      })
    for (const path of ['/architecture', '/docs', '/inspector', '/playground']) {
      if (path !== '/architecture') await page.goto(path)
      if (key && (path === '/playground' || path === '/inspector')) {
        await page.getByLabel('Gateway API key').fill(key)
        await page.getByRole('button', { name: 'Connect', exact: true }).click()
        if (path === '/playground') {
          await expect(page.getByRole('option', { name: 'fake-chat' })).toBeAttached()
          await page.getByLabel('Prompt').fill('Summarize the CacheRelay request lifecycle.')
          if (width === 390) {
            await page.getByRole('button', { name: 'Send request' }).click()
            await expect(page.getByText('BYPASS', { exact: true })).toBeVisible()
          }
        } else {
          await page.getByRole('button', { name: 'Refresh server accounting' }).click()
          await expect(page.getByText(/Recorded chat|fake-chat · 200/).first()).toBeVisible()
        }
      }
      await expect
        .poll(() => page.evaluate(() => document.documentElement.scrollWidth))
        .toBeLessThanOrEqual(width)
      if (width === 390 && path === '/playground') {
        await page.getByRole('button', { name: 'Switch to light theme' }).click()
        await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
        await page.screenshot({
          path: info.outputPath('playground-mobile-light.png'),
          fullPage: true,
        })
      }
    }
  }
})
