import { expect, test } from '@playwright/test'
import { russianMessages as words } from '../src/shared/messages.ru'

test('web runs without Electron, signs in, resumes a file and signs out', async ({ page }) => {
  let signed = false
  let uploaded = false
  let chunk = ''
  await page.route('**/api/**', async route => {
    const req = route.request()
    expect(req.headers()['x-studio']).toBe('web')
    const path = new URL(req.url()).pathname
    if (path === '/api/login') {
      expect(req.postDataJSON().username).toBe('studio')
      signed = true
    }
    if (!signed) return route.fulfill({ status: 401, json: {} })
    if (path === '/api/logout') signed = false
    if (path.startsWith('/api/upload/')) {
      if (path.endsWith('/0/6')) return route.fulfill({ json: { offset: 3 } })
      chunk = req.postDataBuffer()?.toString() ?? ''
      return route.fulfill({ json: { offset: 6, original: 'a'.repeat(64) } })
    }
    if (path === '/api/register') {
      expect(req.postDataJSON()).toMatchObject({ title: 'Demo', ext: 'wav', original: 'a'.repeat(64) })
      uploaded = true
    }
    await route.fulfill({ json: { free: 1e10, meetings: uploaded
      ? [{ id: '1', title: 'Demo', state: 'queued', started: new Date().toISOString() }] : [] } })
  })
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/src/web/index.html')
  await page.getByLabel(words.processingUsername).fill('studio')
  await page.getByLabel(words.processingPassword).fill('controlled password')
  await page.getByRole('button', { name: words.archiveLogin }).click()
  await expect(page.getByText(words.archiveEmpty)).toBeVisible()
  await page.getByRole('button', { name: words.archiveLoad }).click()
  await page.getByLabel(words.archiveFile).setInputFiles({
    name: 'Demo.wav', mimeType: 'audio/wav', buffer: Buffer.from('abcdef'),
  })
  await page.getByRole('button', { name: words.archiveProcess }).click()
  await expect(page.getByText('Demo')).toBeVisible()
  expect(chunk).toBe('def')
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390)
  await page.getByLabel(words.searchTitle).fill('Demo')
  signed = false
  await page.getByRole('button', { name: words.archiveRefresh }).click()
  await expect(page.getByLabel(words.processingPassword)).toBeVisible()
  await page.getByLabel(words.processingPassword).fill('controlled password')
  await page.getByRole('button', { name: words.archiveLogin }).click()
  await expect(page.getByLabel(words.searchTitle)).toHaveValue('Demo')
  await page.getByRole('button', { name: words.archiveExit }).click()
  await expect(page.getByLabel(words.processingPassword)).toHaveValue('')
})

test('a web recording can stop and download after the session expires', async ({ page }) => {
  let authorized = true
  await page.addInitScript(() => {
    navigator.mediaDevices.getUserMedia = async () => {
      const audio = new AudioContext()
      const tone = audio.createOscillator()
      const output = audio.createMediaStreamDestination()
      tone.connect(output)
      tone.start()
      return output.stream
    }
  })
  await page.route('**/api/list', route => route.fulfill({
    status: authorized ? 200 : 401, json: { meetings: [], free: 1e10 },
  }))
  await page.goto('/src/web/index.html')
  await page.getByRole('button', { name: words.archiveNew, exact: true }).click()
  await page.getByRole('button', { name: words.archiveStart }).click()
  const stop = page.getByRole('button', { name: words.stopRecording })
  await expect(stop).toBeVisible()
  authorized = false
  await page.getByRole('button', { name: words.archiveRefresh }).click()
  await expect(page.getByText(words.archiveExpired)).toBeVisible()
  await expect(page.getByText(/^00:0[1-9]$/)).toBeVisible()
  await stop.click()
  await expect(page.getByRole('link', { name: words.archiveLocalCopy })).toBeVisible()
  await expect(page.getByLabel(words.processingPassword)).toBeVisible()
})
