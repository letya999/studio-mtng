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

test('retrying registration keeps the completed upload and its meeting ID', async ({ page }) => {
  let chunks = 0
  const ids: string[] = []
  await page.route('**/api/**', async route => {
    const req = route.request()
    const path = new URL(req.url()).pathname
    if (path.startsWith('/api/upload/')) {
      if (!req.postDataBuffer()?.length) return route.fulfill({ json: { offset: 0 } })
      chunks++
      return route.fulfill({ json: { offset: 3, original: 'a'.repeat(64) } })
    }
    if (path === '/api/register') {
      ids.push(req.postDataJSON().id)
      if (ids.length === 1) return route.fulfill({ status: 503, json: {} })
    }
    await route.fulfill({ json: { free: 1e10, meetings: [] } })
  })
  await page.goto('/src/web/index.html')
  await page.getByRole('button', { name: words.archiveLoad }).click()
  await page.getByLabel(words.archiveFile).setInputFiles({
    name: 'Retry.wav', mimeType: 'audio/wav', buffer: Buffer.from('abc'),
  })
  const send = page.getByRole('button', { name: words.archiveProcess })
  await send.click()
  await expect(page.getByText(words.archiveFailed)).toBeVisible()
  await send.click()
  await expect(send).toBeHidden()
  expect(chunks).toBe(1)
  expect(ids).toEqual([expect.stringMatching(/^[a-f0-9]{32}$/), ids[0]])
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

test('web shares the desktop calendar, directory, filters and speaker editor', async ({ page }) => {
  const at = new Date()
  at.setHours(10, 30, 0, 0)
  let doc = { id: 'a'.repeat(32), state: 'ready', title: 'Design discussion', tags: ['Team'], duration: 15,
    started: at.toISOString(), revision: 1, model: 'demo', original: '', ext: '', summary: 'Plan',
    segments: [{ start: 0, end: 13, speaker: 'Ada', text: 'Test the editor' }] }
  await page.route('**/api/**', async route => {
    const path = new URL(route.request().url()).pathname
    if (path === '/api/save') doc = route.request().postDataJSON()
    const json = path === '/api/list' ? { meetings: [doc, { ...doc, id: 'b'.repeat(32), title: 'Launch' }], free: 1e10 }
      : path === '/api/people' ? [{ name: 'Ada Lovelace', id: 'ada', recordings: [] }]
      : path === '/api/summarySettings' ? { prompts: [] } : doc
    await route.fulfill({ json })
  })
  await page.setViewportSize({ width: 1472, height: 900 })
  await page.goto('/src/web/index.html')
  const nav = page.getByRole('navigation', { name: words.workspace })
  await expect(page.getByLabel(words.calendarView)).toHaveValue('timeGridWeek')
  for (const view of ['timeGridDay', 'listWeek', 'dayGridMonth']) {
    await page.getByLabel(words.calendarView).selectOption(view)
  }
  await expect(page.getByText('Design discussion', { exact: true })).toBeVisible()
  await page.getByText('Design discussion', { exact: true }).click()
  await expect(page.getByRole('heading', { name: words.library, exact: true })).toBeVisible()
  await page.getByRole('button', { name: words.transcriptBySpeaker }).click()
  await page.getByRole('button', { name: words.speakerGroupsMode }).click()
  await expect(page.getByText('Ada', { exact: true }).first()).toBeVisible()
  await page.getByRole('button', { name: words.speakerChronology }).click()
  await page.getByRole('button', { name: words.editTranscriptText }).click()
  await page.getByLabel(words.editTranscriptText).fill('Updated line')
  await page.getByRole('button', { name: words.save, exact: true }).click()
  await expect(page.getByText('Updated line', { exact: true })).toBeVisible()
  await page.getByLabel(words.searchTitle).fill('Design')
  await expect(page.getByText('Launch', { exact: true })).toBeHidden()
  await nav.getByRole('button', { name: words.people }).click()
  await expect(page.getByText('Ada Lovelace')).toBeVisible()
  await nav.getByRole('button', { name: words.prompts }).click()
  await expect(page.getByRole('button', { name: words.addPrompt })).toBeVisible()
  await nav.getByRole('button', { name: words.settings }).click()
  await page.getByLabel(words.theme).selectOption('dark')
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
  await page.setViewportSize({ width: 390, height: 844 })
  await page.getByRole('button', { name: words.showSidebar }).click()
  await nav.getByRole('button', { name: words.library }).click()
  await page.getByRole('button', { name: /Design discussion/ }).click()
  await expect(page.getByRole('heading', { name: 'Design discussion' })).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390)
})

test('signing back in over a modal keeps the calendar draft editable', async ({ page }) => {
  await page.route('**/api/list', route => route.fulfill({ json: { meetings: [], free: 1e10 } }))
  await page.route('**/api/calendarWrite', route => route.fulfill({ status: 401, json: {} }))
  await page.route('**/api/login', route => route.fulfill({ json: {} }))
  await page.goto('/src/web/index.html')
  await page.getByRole('button', { name: words.createCalendarEvent }).click()
  const draft = page.getByRole('dialog', { name: words.createCalendarEvent })
  await draft.getByLabel(words.calendars).selectOption({ index: 1 })
  await draft.getByLabel(words.calendarEventTitle).fill('Draft')
  await draft.getByRole('button', { name: words.save, exact: true }).click()
  await page.getByLabel(words.processingUsername).fill('studio')
  await page.getByLabel(words.processingPassword).fill('controlled password')
  await page.getByRole('button', { name: words.archiveLogin }).click()
  await expect(draft.getByLabel(words.calendarEventTitle)).toHaveValue('Draft')
  await draft.getByLabel(words.calendarEventTitle).fill('Updated draft')
})
