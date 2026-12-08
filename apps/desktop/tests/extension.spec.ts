import { expect, test } from '@playwright/test'

const setup = { folder: 'C:\\Studio\\resources\\meet-extension', key: 'qa-only-test-pairing-key' }
const url = '/resources/meet-extension/popup.html'

test('Chrome pairs with copied details and displays the supplied installation folder', async ({ page }) => {
  await page.addInitScript(() => {
    let folder = ''
    Object.defineProperty(window, 'chrome', { configurable: true, value: { runtime: {
      sendMessage: async (message: Record<string, string>) => {
        if (message.studio === 'pair' && message.key === 'qa-only-test-pairing-key') folder = message.folder
        return { connection: folder ? 'connected' : 'unpaired', folder }
      },
    } } })
  })
  await page.goto(url)
  await expect(page.getByRole('status')).toHaveText('Connect to Studio')
  await page.getByLabel('Connection details').fill(JSON.stringify(setup))
  await page.getByRole('button', { name: 'Connect', exact: true }).click()
  await expect(page.getByRole('status')).toHaveText('Connected to Studio')
  await page.getByRole('button', { name: 'Connection', exact: true }).click()
  await expect(page.getByText(setup.folder, { exact: true })).toBeVisible()
  await expect(page.getByLabel('Connection details')).toHaveValue('')
})

for (const service of ['Google Meet', 'Zoom', 'Slack Huddle', 'Yandex Telemost']) {
  test(`Chrome offers recording for joined ${service} calls`, async ({ page }) => {
    await page.addInitScript((provider) => {
      let joined = false
      const runtime = { sendMessage: async (message: { studio: string; tab?: number }) => {
        if (message.studio === 'open') {
          document.documentElement.dataset.opened = String(message.tab)
          return { connection: 'connected' }
        }
        return { connection: 'connected', service: provider, joined, tab: 7, state: 'ready' }
      } }
      window.addEventListener('qa-join', () => { joined = true })
      window.close = () => {}
      Object.defineProperty(window, 'chrome', { configurable: true, value: { runtime } })
    }, service)
    await page.goto(url)
    await expect(page.getByRole('heading', { name: service })).toBeVisible()
    await expect(page.getByText('Service open. Join the call.')).toBeVisible()
    await expect(page.getByRole('button', { name: 'Record call' })).toBeHidden()
    await page.evaluate(() => window.dispatchEvent(new Event('qa-join')))
    await page.getByRole('button', { name: 'Record call' }).click()
    await expect(page.locator('html')).toHaveAttribute('data-opened', '7')
  })
}
