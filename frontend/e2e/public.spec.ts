import { createRequire } from 'node:module'
import { expect, test, type Page } from '@playwright/test'
import { readFileSync } from 'node:fs'

const axeScript = readFileSync(
  createRequire(import.meta.url).resolve('axe-core/axe.min.js'),
  'utf8',
)
test.use({ launchOptions: { ignoreDefaultArgs: ['--hide-scrollbars'] } })
const models = { object: 'list', data: [{ object: 'model', id: 'fake-chat' }] }
async function connect(page: Page, key: string) {
  await page.getByLabel('Gateway API key').fill(key)
  await page.getByRole('button', { name: 'Connect', exact: true }).click()
}

test('the public journey never touches the gateway', async ({ page }, info) => {
  test.setTimeout(180_000)
  const calls: string[] = []
  await page.route(/\/(health|v1|metrics)(\/|$)/, (route) => {
    calls.push(new URL(route.request().url()).pathname)
    return route.abort()
  })
  const pages = [
    ['/', 'overview'],
    ['/architecture', 'architecture'],
    ['/architecture?view=systems', 'systems'],
    ['/architecture?view=engineering', 'engineering'],
    ['/benchmarks?workload=burst', 'benchmarks'],
    ['/demo', 'demo'],
    ['/playground', 'playground'],
    ['/docs', 'docs'],
    ['/inspector', 'inspector'],
    ['/cache', 'cache'],
    ['/usage', 'usage'],
    ['/providers', 'providers'],
  ] as const
  for (const [path, name] of pages) {
    await page.goto(path)
    await expect(page.locator('main h1')).toBeVisible()
    await expect(page.getByRole('alert')).toHaveCount(0)
    if (name === 'overview') {
      await expect(
        page.getByRole('link', { name: 'Explore Architecture', exact: true }),
      ).toBeVisible()
      await expect(
        page.getByRole('link', { name: 'Connect to Gateway', exact: true }),
      ).toBeVisible()
    }
    if (name === 'architecture') {
      await page.reload()
      await expect(page.getByRole('button', { name: 'Play', exact: true })).toBeVisible()
    }
    if (name === 'engineering')
      await page.getByText('How can two workers share one cold generation?').click()
    if (name === 'benchmarks') {
      await expect(page.getByText(/Historical Benchmark Results/)).toBeVisible()
      await expect(page.getByRole('table', { name: 'Benchmark comparison' })).toBeVisible()
    }
    if (name === 'playground') {
      if (process.env.CACHERELAY_PUBLIC_TEST === '1') {
        await expect(page.getByText('Gateway disconnected')).toBeVisible()
        await expect(page.getByLabel('Gateway API key')).toHaveCount(0)
      }
      await page.getByLabel('Prompt').fill('Example in the public editor')
      await expect(page.getByRole('button', { name: 'Send request' })).toBeDisabled()
      await page.getByText('cURL (Bash)', { exact: true }).click()
      await expect(page.getByLabel('cURL (Bash)')).toContainText('YOUR_GATEWAY_API_KEY')
    }
    if (name === 'demo' || name === 'systems') {
      const example = page.getByLabel('Distributed systems example')
      await expect(example.locator('option')).toHaveCount(7)
      for (let i = 0; i < 7; i++) {
        await example.selectOption(String(i))
        await page.getByRole('button', { name: 'Next', exact: true }).click()
        await expect(page.getByText('Step 2 of 3')).toBeVisible()
      }
    }
    for (const width of [360, 390, 768, 1024, 1440, 1920]) {
      await page.setViewportSize({ width, height: 960 })
      await page.evaluate(() => document.fonts.ready)
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth),
        name,
      ).toBeLessThanOrEqual(width)
      if (width === 390 || width === 1440) {
        const theme = width === 390 ? 'light' : 'dark'
        if ((await page.locator('html').getAttribute('data-theme')) !== theme)
          await page.getByRole('button', { name: 'Switch to ' + theme + ' theme' }).click()
        await page.evaluate(axeScript)
        const violations = await page.evaluate(async () =>
          (
            await window.axe.run({
              runOnly: {
                type: 'tag',
                values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'],
              },
            })
          ).violations.map((v) => [v.id, v.nodes.map((n) => n.target)]),
        )
        expect.soft(violations, name).toEqual([])
        await page.screenshot({
          path: info.outputPath(name + '-' + width + '.png'),
          fullPage: true,
        })
      }
    }
  }
  expect(calls).toEqual([])
})

test('public production headers, navigation, and saved theme', async ({ page }) => {
  test.skip(process.env.CACHERELAY_PUBLIC_TEST !== '1', 'Build the public artifact first.')
  const errors: string[] = []
  page.on('console', (message) => {
    if (message.type() === 'error') errors.push(message.text())
  })
  page.on('pageerror', (error) => errors.push(error.message))
  await page.setViewportSize({ width: 390, height: 844 })
  const response = await page.goto('/')
  expect(response?.headers()['content-security-policy']).toContain("connect-src 'none'")
  await expect(page.getByRole('link', { name: 'View source on GitHub' })).toHaveAttribute(
    'href',
    'https://github.com/Ritiksharma-06/Cacherelay-llm-gateway-semantic-cache',
  )
  await page.getByRole('link', { name: 'Connect to Gateway' }).click()
  await expect(page.getByRole('heading', { name: 'Gateway disconnected' })).toBeVisible()
  await expect(page.getByLabel('Gateway API key')).toHaveCount(0)
  await page.getByRole('button', { name: 'Switch to light theme' }).click()
  await page.getByRole('button', { name: 'Open navigation' }).press('Enter')
  await page.getByRole('dialog').getByRole('link', { name: 'Architecture Explorer' }).click()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(page).toHaveTitle('Architecture Explorer · CacheRelay')
  await page.reload()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
  await expect(page.getByRole('button', { name: 'Switch to dark theme' })).toBeVisible()
  await page.goBack()
  await expect(page.getByRole('heading', { name: 'Gateway disconnected' })).toBeVisible()
  await page.goForward()
  await expect(page).toHaveTitle('Architecture Explorer · CacheRelay')
  const missing = await page.goto('/unknown/nested/page')
  expect(missing?.status()).toBe(200)
  await expect(page.getByRole('heading', { name: 'Page not found' })).toBeVisible()
  await page.getByRole('link', { name: 'Back to overview' }).click()
  await expect(page).toHaveTitle('Overview · CacheRelay')
  const entry = await page.locator('script[type=module]').getAttribute('src')
  const asset = await page.request.get(entry!)
  expect(asset.headers()['cache-control']).toBe('public, max-age=31536000, immutable')
  expect(errors).toEqual([])
})

test('the map stays fitted on first load near the scrollbar threshold', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 728 })
  await page.addInitScript(() => {
    document.addEventListener('DOMContentLoaded', () => {
      const style = document.createElement('style')
      style.textContent = `
        .map-viewport { width: 1108px; max-height: 474px; scrollbar-color: auto; }
        .map-viewport::-webkit-scrollbar { width: 16px; height: 16px; }
      `
      document.head.append(style)
    })
  })
  await page.goto('/architecture')
  const viewport = page.getByRole('region', { name: /System architecture/ })
  await expect(viewport).toBeVisible()
  const sizes = await viewport.evaluate(async (element) => {
    const sizes: [number, number, number][] = []
    for (let frame = 0; frame < 30; frame++) {
      await new Promise(requestAnimationFrame)
      sizes.push([element.clientWidth, element.clientHeight, element.scrollHeight])
    }
    return sizes
  })
  expect(new Set(sizes.map((size) => size.join(','))).size).toBe(1)
  expect(sizes[0]![2]).toBeLessThanOrEqual(sizes[0]![1])
})

test('local lifecycle playback, branching, viewport controls and reduced motion', async ({
  page,
}, info) => {
  test.setTimeout(60_000)
  await page.setViewportSize({ width: 1440, height: 960 })
  await page.goto('/architecture')
  const scenario = page.getByLabel('Conceptual scenario')
  await expect(scenario.locator('option')).toHaveCount(8)
  const calls: string[] = []
  page.on('request', (request) => calls.push(request.resourceType()))
  await page.getByLabel('Playback speed').selectOption('2')
  await page.getByRole('button', { name: 'Play', exact: true }).click()
  await expect(page.getByRole('status')).toContainText('Step 2')
  await page.getByRole('button', { name: 'Pause' }).click()
  await page.getByRole('button', { name: 'Previous step' }).click()
  await expect(page.getByRole('status')).toContainText('Step 1')
  const map = page.locator('.system-map')
  await expect(map).toHaveCSS('transform', 'none')
  const widthBeforeZoom = (await map.boundingBox())!.width
  await page.getByRole('button', { name: 'Zoom in' }).click()
  await expect.poll(async () => (await map.boundingBox())!.width).toBeGreaterThan(widthBeforeZoom)
  await page.getByRole('button', { name: 'Fit to view' }).click()
  await page.getByRole('button', { name: 'Fullscreen view' }).click()
  await expect(page.getByRole('dialog')).toBeVisible()
  await expect(map).toHaveCSS('transform', 'none')
  await page.keyboard.press('Escape')
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Fullscreen view' })).toBeFocused()
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await expect(page.locator('.packet')).toBeHidden()
  for (let i = 0; i < 8; i++) {
    await scenario.selectOption(String(i))
    await page.getByRole('button', { name: 'Reset simulation' }).click()
    const next = page.getByRole('button', { name: 'Next step' })
    const count = await page.locator('.sim-progress i').count()
    for (let n = 1; n < count; n++) await next.press('Enter')
    await expect(next).toBeDisabled()
    await expect(page.getByRole('status')).toContainText('Step ' + count + ' / ' + count)
  }
  await scenario.selectOption({ label: 'Semantic cache hit' })
  await page.getByRole('button', { name: 'Similarity search' }).click()
  await expect(page.getByText(/0.94 cosine/)).toBeVisible()
  await page.screenshot({ path: info.outputPath('lifecycle.png'), fullPage: true })
  expect(calls).toEqual([])
})

test('invalid and revoked keys clear private drafts and never submit on reconnect', async ({
  page,
}) => {
  test.skip(process.env.CACHERELAY_PUBLIC_TEST === '1', 'Requires the connected console build.')
  let status = 401
  let submitted = 0
  await page.route('**/v1/models', (route) => route.fulfill({ status, json: models }))
  await page.route('**/v1/chat/completions', (route) => {
    submitted++
    return route.abort()
  })
  await page.goto('/playground')
  await connect(page, 'invalid-fixture')
  await expect(page.getByRole('alert')).toContainText('401')
  await page.getByRole('navigation').getByRole('link', { name: 'Architecture Explorer' }).click()
  await expect(page.getByLabel('Conceptual scenario')).toBeVisible()
  await page.getByRole('navigation').getByRole('link', { name: 'API Playground' }).click()
  status = 200
  await page.getByLabel('Prompt').fill('Preserve this public draft')
  await connect(page, 'first-fixture')
  await expect(page.getByRole('button', { name: 'Send request' })).toBeEnabled()
  await expect(page.getByLabel('Prompt')).toHaveValue('Preserve this public draft')
  await page.getByLabel('Prompt').fill('Private session example')
  status = 401
  await page.getByRole('button', { name: 'Refresh models' }).click()
  await expect(page.getByRole('alert')).toContainText('401')
  await expect(page.getByLabel('Prompt')).not.toHaveValue('Private session example')
  status = 200
  await connect(page, 'second-fixture')
  await expect(page.getByRole('button', { name: 'Send request' })).toBeEnabled()
  await page.getByRole('button', { name: 'Disconnect key' }).click()
  await expect(page.getByRole('button', { name: 'Send request' })).toBeDisabled()
  expect(submitted).toBe(0)
  expect(
    await page.evaluate(() => [Object.keys(localStorage), Object.keys(sessionStorage)]),
  ).toEqual([[], []])
})
