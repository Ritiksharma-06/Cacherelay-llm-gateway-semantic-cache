import { expect, test } from '@playwright/test'

test.beforeEach(async ({ page }) => {
  await page.route('**/health/live', (route) => route.fulfill({ json: { status: 'alive' } }))
  await page.route('**/health/ready', (route) =>
    route.fulfill({ json: { status: 'ready', checks: { redis: 'up', postgres: 'up' } } }),
  )
})

test('desktop navigation, deep links, theme and fallback', async ({ page }) => {
  await page.goto('/')
  await page.getByRole('link', { name: 'Connect to Gateway', exact: true }).click()
  await expect(page.getByText('Ready', { exact: true })).toBeVisible()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
  await page.getByRole('button', { name: 'Switch to light theme' }).click()
  await page.reload()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
  await page.getByRole('button', { name: 'Switch to dark theme' }).click()
  await page.getByRole('button', { name: 'Collapse sidebar' }).click()
  const links = page.getByRole('navigation').getByRole('link')
  await expect(links).toHaveCount(10)
  for (const link of (await links.all()).slice(1)) {
    const label = await link.getAttribute('aria-label')
    await link.click()
    await expect(page.getByRole('heading', { level: 1 })).toHaveText(label!)
  }
  await page.reload()
  await expect(page.getByRole('heading', { name: 'API Documentation' })).toBeVisible()
  await page.goto('/no-such-page')
  await page.getByRole('link', { name: 'Back to overview' }).click()
  await expect(page.getByRole('heading', { name: 'Overview' })).toBeVisible()
})

for (const width of [320, 390, 768, 1024, 1440]) {
  test('layout and keyboard navigation at ' + width, async ({ page }) => {
    await page.setViewportSize({ width, height: 850 })
    await page.goto('/')
    await page.getByRole('link', { name: 'Connect to Gateway', exact: true }).click()
    await expect(page.getByText('Ready', { exact: true })).toBeVisible()
    await page.evaluate(() => document.fonts.ready)
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(
      width,
    )
    if (width < 1024) {
      const menu = page.getByRole('button', { name: 'Open navigation' })
      await menu.click()
      await expect(page.getByRole('dialog')).toBeVisible()
      await page.keyboard.press('Escape')
      await expect(menu).toBeFocused()
      await menu.press('Enter')
      await page.getByRole('navigation').getByRole('link', { name: 'Request Inspector' }).click()
      await expect(page.getByRole('dialog')).toHaveCount(0)
      await expect(page.getByRole('heading', { name: 'Request Inspector' })).toBeVisible()
    }
  })
}
