import { expect, test, type Page } from '@playwright/test'
import { webSettingsGroups } from '../src/renderer/features/settings/sections'
import { russianMessages as words } from '../src/shared/messages.ru'

const settingsSections = webSettingsGroups.flatMap(group => group.items)

// Allow the shared renderer to compile on a cold Windows Vite server.
test.setTimeout(120_000)

async function workspaceAction(page: Page, name: string) {
  await page.getByRole('button', { name: words.workspaceActions }).click()
  await page.getByRole('menuitem', { name }).click()
}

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
  await workspaceAction(page, words.importMedia)
  await page.getByLabel(words.archiveFile).setInputFiles({
    name: 'Demo.wav', mimeType: 'audio/wav', buffer: Buffer.from('abcdef'),
  })
  await page.getByRole('button', { name: words.archiveProcess }).click()
  await expect(page.getByText('Demo')).toBeVisible()
  expect(chunk).toBe('def')
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390)
  await page.getByLabel(words.searchTitle).fill('Demo')
  signed = false
  await workspaceAction(page, words.refreshCalendar)
  await expect(page.getByLabel(words.processingPassword)).toBeVisible()
  await page.getByLabel(words.processingPassword).fill('controlled password')
  await page.getByRole('button', { name: words.archiveLogin }).click()
  await expect(page.getByLabel(words.searchTitle)).toHaveValue('Demo')
  await workspaceAction(page, words.archiveExit)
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
  await workspaceAction(page, words.importMedia)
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
  await page.getByRole('button', { name: words.startRecording, exact: true }).click()
  await page.getByRole('button', { name: words.archiveStart }).click()
  const stop = page.getByRole('button', { name: words.stopRecording })
  await expect(stop).toBeVisible()
  authorized = false
  await workspaceAction(page, words.refreshCalendar)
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
  await expect(page.getByText(words.textSyncMedia)).toBeVisible()
  await expect(page.locator('audio')).toHaveCount(0)
  await page.getByRole('button', { name: words.archiveResults, exact: true }).click()
  await expect(page.getByRole('button', { name: words.archiveReprocess })).toHaveCount(0)
  await page.locator('.tabs').getByRole('button', { name: words.transcript, exact: true }).click()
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
  const settings = page.getByRole('navigation', { name: words.settings })
  await expect(settings.getByRole('button')).toHaveText(settingsSections.map(key => words[key]))
  await expect(page.getByRole('heading', { level: 1 })).toHaveText(words.appearance)
  await settings.getByRole('button', { name: words.calendars }).click()
  await expect(page.getByRole('heading', { name: words.calendarConnections })).toBeVisible()
  await settings.getByRole('button', { name: words.appearance }).click()
  await page.getByRole('combobox', { name: words.theme, exact: true }).selectOption('dark')
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
  await page.setViewportSize({ width: 390, height: 844 })
  await page.getByRole('button', { name: words.showSidebar }).click()
  await page.getByRole('button', { name: words.backFromSettings }).click()
  await expect(page.getByRole('heading', { level: 1 })).toHaveText(words.prompts)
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

test('web groups shared controls and keeps device preferences in this browser', async ({ page }) => {
  const unexpected: string[] = []
  const models = ['model-a', 'model-b'].map(id => ({ id, role: 'russian', ready: true, bytes: 1024 }))
  await page.route('**/api/**', async route => {
    const path = new URL(route.request().url()).pathname
    if (path === '/api/list') return route.fulfill({ json: {
      meetings: [], free: 4 * 1024 ** 3, models, defaultModel: 'model-a',
      services: { calendar: true, folder: 'Studio exports', provider: 'summary.example.test' },
    } })
    if (path === '/api/events') return route.fulfill({ json: { events: [] } })
    if (path === '/api/summarySettings') return route.fulfill({ json: { prompts: [], agents: [] } })
    if (path === '/api/diagnostics') return route.fulfill({ json: [] })
    unexpected.push(path)
    await route.fulfill({ status: 400 })
  })
  await page.goto('/src/web/index.html')
  const nav = page.getByRole('navigation', { name: words.workspace })
  const settings = page.getByRole('navigation', { name: words.settings })
  page.setDefaultTimeout(8000)
  const section = (name: string) => settings.getByRole('button', { name, exact: true }).click()
  await nav.getByRole('button', { name: words.settings }).click()
  await expect(settings.getByRole('button')).toHaveText(settingsSections.map(key => words[key]))
  await page.getByLabel(words.calendarZone, { exact: true }).fill('Europe/Moscow')
  await page.getByLabel(words.calendarZone, { exact: true }).blur()
  await section(words.calendars)
  await page.locator('summary.account-summary').filter({ hasText: 'Studio Meeting' }).click()
  await page.getByLabel(words.localName, { exact: true }).first().fill('Planning')
  await page.getByLabel(words.localName, { exact: true }).first().blur()
  await expect(page.locator('summary').filter({ hasText: 'Planning' })).toBeVisible()
  await page.getByRole('button', { name: words.calendarPause }).click()
  await expect(page.getByRole('button', { name: words.calendarResume })).toBeVisible()
  await page.getByRole('button', { name: words.calendarResume }).click()
  await page.getByLabel(words.calendarPoll).uncheck()
  await section(words.plugins)
  await expect(page.getByRole('button', { name: words.installStudioPlugin })).toBeVisible()
  await section(words.googleIntegration)
  await expect(page.getByRole('button', { name: words.chooseGoogleClient })).toBeVisible()
  await expect(page.getByRole('button', { name: words.addGoogleAccount })).toBeDisabled()
  await expect(page.getByText('Studio exports')).toBeVisible()
  await section(words.recordingMode)
  await page.getByRole('combobox', { name: words.captureModeLabel, exact: true }).selectOption('video')
  await page.getByLabel(words.processingLive).check()
  await expect(page.getByLabel(words.archiveShare)).toBeHidden()
  await page.getByLabel(words.webCollapseOnShare).check()
  await expect(page.getByLabel(words.audioOutput)).toBeVisible()
  await page.getByText(words.transcriptionDefaults, { exact: true }).click()
  await page.getByRole('combobox', { name: words.model, exact: true }).selectOption('model-b')
  await page.getByLabel(words.archiveShare).check()
  await section(words.paths)
  await expect(page.getByText(new URL(page.url()).origin, { exact: true })).toBeVisible()
  await expect(page.getByLabel(words.processingPassword)).toBeHidden()
  await section(words.dictationSetup)
  await page.getByText(words.dictationDictionary, { exact: true }).click()
  await page.getByLabel(words.dictationSignal).check()
  await page.getByRole('combobox', { name: words.dictationDelivery, exact: true }).selectOption('copy')
  await page.getByLabel(words.dictationButton).check()
  await page.getByRole('combobox', { name: words.webProbeShortcut }).selectOption('F9')
  await page.getByLabel(words.dictationHold).check()
  await expect(page.getByLabel(words.audioOutput)).toBeVisible()
  await page.getByLabel(words.dictationDictionary).fill('studio = Studio')
  await page.getByRole('button', { name: words.save, exact: true }).click()
  await section(words.destinations)
  await expect(page.getByText('Studio exports')).toHaveCount(3)
  await section(words.paths)
  await expect(page.getByText('4.0 ' + words.archiveFree)).toBeVisible()
  for (const name of [words.transcriptSettings, words.serverSync, words.advancedSettings]) {
    await expect(settings.getByRole('button', { name, exact: true })).toHaveCount(0)
  }
  await expect(page.getByRole('button', { name: words.showLogs })).toBeHidden()
  await section(words.diagnostics)
  await page.getByRole('button', { name: words.showLogs }).click()
  await expect(page.locator('.log-list')).toContainText('list')
  await section(words.appearance)
  await page.getByLabel(words.language).selectOption('en')
  await expect(page.locator('html')).toHaveAttribute('lang', 'en')
  await page.getByLabel('Interface language').selectOption('ru')
  await page.getByRole('button', { name: words.backFromSettings }).click()
  await nav.getByRole('button', { name: words.aiAgents }).click()
  await expect(page.getByText('summary.example.test')).toBeVisible()
  await nav.getByRole('button', { name: words.models }).click()
  await page.getByRole('radio', { name: /model-b/ }).check()
  await page.reload()
  await nav.getByRole('button', { name: words.models }).click()
  await expect(page.getByRole('radio', { name: /model-b/ })).toBeChecked()
  await nav.getByRole('button', { name: words.settings }).click()
  await expect(page.getByLabel(words.calendarZone, { exact: true })).toHaveValue('Europe/Moscow')
  await section(words.recordingMode)
  await expect(page.getByLabel(words.webCollapseOnShare)).toBeChecked()
  await page.getByText(words.transcriptionDefaults, { exact: true }).click()
  await expect(page.getByRole('combobox', { name: words.model, exact: true })).toHaveValue('model-b')
  await expect(page.getByLabel(words.archiveShare)).toBeChecked()
  await section(words.calendars)
  await expect(page.getByLabel(words.calendarPoll)).not.toBeChecked()
  await expect(page.locator('summary').filter({ hasText: 'Planning' })).toBeVisible()
  await section(words.dictationSetup)
  await page.getByText(words.dictationDictionary, { exact: true }).click()
  await expect(page.getByLabel(words.dictationDictionary)).toHaveValue('studio = Studio')
  await expect(page.getByLabel(words.dictationSignal)).toBeChecked()
  await expect(page.getByRole('combobox', { name: words.dictationDelivery, exact: true })).toHaveValue('copy')
  await expect(page.getByLabel(words.dictationButton)).toBeChecked()
  await expect(page.getByLabel(words.dictationHold)).toBeChecked()
  await section(words.recordingMode)
  await expect(page.getByRole('combobox', { name: words.captureModeLabel, exact: true })).toHaveValue('video')
  await expect(page.getByLabel(words.processingLive)).toBeChecked()
  await section(words.paths)
  await page.getByRole('button', { name: words.archiveTrash, exact: true }).click()
  await expect(page.getByRole('button', { name: words.archiveAll, exact: true })).toBeVisible()
  expect(unexpected).toEqual([])
})

test('the nine web settings pages fit a phone', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.route('**/api/list', route => route.fulfill({ json: { meetings: [], free: 1024 } }))
  await page.route('**/api/summarySettings', route => route.fulfill({ json: { agents: [], prompts: [] } }))
  await page.goto('/src/web/index.html')
  const sidebar = page.getByRole('button', { name: words.showSidebar })
  await sidebar.click()
  await page.getByRole('button', { name: words.settings, exact: true }).click()
  const settings = page.getByRole('navigation', { name: words.settings })
  await expect(settings.getByRole('group')).toHaveCount(4)
  await expect(settings.getByRole('button')).toHaveCount(9)
  for (const key of settingsSections) {
    await settings.getByRole('button', { name: words[key], exact: true }).click()
    await expect(settings).toBeHidden()
    await expect(page.getByRole('heading', { level: 1 })).toHaveText(words[key])
    const pane = page.locator('.scroll-pane')
    expect(await pane.evaluate(el => el.scrollWidth - el.clientWidth), key).toBeLessThanOrEqual(1)
    await sidebar.click()
  }
})

test('web reviews an uploaded plugin, saves OAuth JSON and adds a Drive destination', async ({ page }) => {
  const manifest = { id: 'example', version: '1.0.0', api: 1, kind: 'api', name: 'Example API' }
  let installed = false
  let configured = false
  let connected = false
  let saved = false
  await page.route('**/api/**', async route => {
    const name = new URL(route.request().url()).pathname.split('/').at(-1)
    const args = route.request().postDataJSON()
    let json: unknown = {}
    if (name === 'list') json = { meetings: [], free: 1024, profile: {
      events: [], calendars: [], calendar_plugins: [], calendar_accounts: [],
      accounts: connected ? [{ id: 'abc', name: 'Fixture', email: 'fixture@example.test' }] : [],
      google_oauth_path: configured ? 'web.json' : null, oauthRedirect: 'https://example.test/api/oauth',
      destinations: saved ? [{ id: 'dest', account: 'abc', label: 'Team docs', folder: 'team', kind: 'video', type: 'drive' }] : [],
    } }
    else if (name === 'summarySettings') json = { agents: [], prompts: [], harnesses: installed ? [manifest] : [],
      calendarPackages: [{ id: 'example', name: 'Test Calendar', version: '1.0.0' }] }
    else if (name === 'previewStudioPlugin') {
      expect(args).toEqual({ suffix: '.stplug', content: Buffer.from('fixture').toString('base64') })
      json = { type: 'harness', manifest, digest: 'verified', environment: [], source: JSON.stringify(manifest),
        update: { previous: '', additions: [], reconnect: false } }
    } else if (name === 'installStudioPlugin') {
      expect(args.digest).toBe('verified')
      installed = true
    } else if (name === 'setOAuthClient') {
      expect(args).toEqual({ content: '{"web":{}}' })
      configured = true
    } else if (name === 'authorize') {
      expect(configured).toBeTruthy()
      connected = true
      json = 'about:blank'
    } else if (name === 'folders') json = [{ id: 'team', name: 'Engineering' }]
    else if (name === 'driveFolder') {
      expect(args).toEqual({ account: 'abc', folder: 'team', kind: 'video' })
      saved = true
    } else if (name === 'import') {
      expect(args).toMatchObject({ title: 'Demo', audio: '', text_only: true,
        segments: [{ start: 0, end: 1, speaker: 'A', text: 'Hello' }] })
      expect(JSON.stringify(args)).not.toContain('private')
    } else throw new Error('Unexpected action ' + name)
    await route.fulfill({ json })
  })
  await page.goto('/src/web/index.html')
  const click = (name: string) => page.getByRole('button', { name, exact: true }).click()
  async function upload(label: string, name: string, text: string) {
    const waiting = page.waitForEvent('filechooser')
    await click(label)
    await (await waiting).setFiles({ name, mimeType: 'application/octet-stream', buffer: Buffer.from(text) })
  }
  await click(words.settings)
  await click(words.plugins)
  await expect(page.getByRole('heading', { name: words.pluginCatalog })).toBeVisible()
  await expect(page.getByText('Test Calendar', { exact: true })).toBeVisible()
  await upload(words.installStudioPlugin, 'sample.stplug', 'fixture')
  await expect(page.getByRole('dialog')).toContainText(manifest.name)
  await click(words.pluginInstallConfirm)
  await expect(page.locator('.plugin-row').filter({ hasText: manifest.name })).toBeVisible()
  await click(words.googleIntegration)
  await expect(page.getByText(/example.test\/api\/oauth/)).toBeVisible()
  await upload(words.chooseGoogleClient, 'client.json', '{"web":{}}')
  await page.getByText(words.googleClientSettings, { exact: true }).click()
  await expect(page.getByText('web.json')).toBeVisible()
  await expect(page.getByRole('button', { name: words.replaceGoogleClient })).toBeVisible()
  await click(words.addGoogleAccount)
  await expect(page.getByText('fixture@example.test')).toBeVisible()
  await click(words.destinations)
  await click(words.listFolders)
  await page.getByRole('combobox', { name: words.chooseFolder }).selectOption('team')
  await click(words.driveFolder)
  await expect(page.getByText('Team docs')).toBeVisible()
  await click(words.paths)
  await upload(words.importHistory, 'transcript.json', JSON.stringify({
    source_path: '/private/Demo.mp4', metadata: { marker: 'private' },
    segments: [{ start: 0, end: 1, speaker: 'A', text: 'Hello' }],
  }))
  await expect(page.getByText(words.historyImported + ' · 1')).toBeVisible()
})

test('audio test detects a silent cable, keeps a quiet microphone sample and sends it only on request', async ({ page }) => {
  test.setTimeout(45000)
  let requests = 0
  await page.addInitScript(() => {
    navigator.mediaDevices.enumerateDevices = async () => [
      { kind: 'audioinput', deviceId: 'default', label: 'CABLE Output' },
      { kind: 'audioinput', deviceId: 'mic', label: 'Quiet USB' },
    ] as MediaDeviceInfo[]
    navigator.mediaDevices.getUserMedia = async options => {
      const quiet = JSON.stringify(options).includes('"mic"')
      const audio = new AudioContext()
      const tone = audio.createOscillator()
      const gain = audio.createGain()
      gain.gain.value = quiet ? 0.002 : 0
      const output = audio.createMediaStreamDestination()
      tone.connect(gain).connect(output)
      tone.start()
      const track = output.stream.getAudioTracks()[0]
      Object.defineProperty(track, 'label', { value: quiet ? 'Quiet USB' : 'CABLE Output' })
      const stop = track.stop.bind(track)
      track.stop = () => { stop(); void audio.close() }
      return output.stream
    }
  })
  await page.route('**/api/list', route => route.fulfill({ json: { meetings: [], free: 1024 } }))
  await page.route('**/api/dictate', route => {
    requests++
    expect(route.request().postDataJSON()).toMatchObject({ language: 'auto', languages: ['ru', 'en'] })
    const pcm = Buffer.from(route.request().postDataJSON().pcm, 'base64')
    expect(pcm.length).toBeGreaterThan(0)
    return route.fulfill({ json: 'Test phrase' })
  })
  await page.goto('/src/web/index.html')
  const button = (name: string) => page.getByRole('button', { name, exact: true })
  await button(words.settings).click()
  await button(words.diagnostics).click()
  await page.getByRole('checkbox', { name: words.dictationTrace }).check()
  await button(words.dictationSetup).click()
  await page.getByRole('combobox', { name: words.dictationSpeechLanguage, exact: true }).selectOption('auto')
  await expect(page.getByText(words.webDictationAutoHint)).toBeVisible()
  await page.getByLabel(words.dictationPreferredLanguages).fill('invalid')
  await button(words.save).click()
  await expect(page.getByRole('alert')).toHaveText(words.dictationLanguageError)
  await page.getByLabel(words.dictationPreferredLanguages).fill('ru, en, ru')
  await button(words.save).click()
  await button(words.audioTestOutput).click()
  await expect(page.getByText(words.audioPlayed)).toBeVisible()
  await button(words.pcmStart).click()
  await expect(page.getByText(words.pcmListening)).toBeVisible()
  await button(words.pcmStop).click()
  await expect(page.getByRole('alert')).toHaveText(words.pcmCable)
  await expect(button(words.listen)).toBeHidden()
  await page.getByRole('combobox', { name: words.audioInput }).selectOption('mic')
  await expect(page.getByText(words.pcmCable)).toBeHidden()
  await page.getByRole('combobox', { name: words.webProbeShortcut }).selectOption('F9')
  await page.getByLabel(words.dictationHold).check()
  await page.keyboard.down('F9')
  await expect(page.getByText(/dB/)).toBeVisible()
  await page.keyboard.up('F9')
  await expect(page.getByText(words.pcmSample)).toBeVisible()
  await button(words.listen).click()
  await expect(button(words.listen)).toBeEnabled()
  await expect(page.getByText(words.pcmLow)).toBeVisible()
  expect(requests).toBe(0)
  await button(words.webDictate).click()
  await expect(page.getByRole('textbox', { name: words.dictationDraftMode, exact: true })).toHaveValue('Test phrase')
  expect(requests).toBe(1)
  await button(words.diagnostics).click()
  await expect(page.getByRole('textbox', { name: words.dictationTrace })).toHaveValue('Test phrase')
  expect(await page.evaluate(() => sessionStorage.getItem('studio.diagnostics'))).not.toContain('Test phrase')
  await page.getByRole('checkbox', { name: words.dictationTrace }).uncheck()
  await expect(page.getByRole('textbox', { name: words.dictationTrace })).toHaveCount(0)
  await button(words.recordingMode).click()
  await expect(page.getByRole('combobox', { name: words.audioInput })).toHaveValue('mic')
  await workspaceAction(page, words.startDictation)
  const dialog = page.getByRole('dialog', { name: words.dictation })
  await expect(dialog.getByText(/dB/)).toBeVisible()
  await dialog.getByRole('button', { name: words.stopRecording }).click()
  await expect(dialog.getByText(words.pcmSample)).toBeVisible()
  await page.keyboard.press('Escape')
  expect(requests).toBe(1)
})

test('a blocked microphone suggests how to restore access', async ({ page }) => {
  await page.addInitScript(() => {
    navigator.mediaDevices.getUserMedia = async () => { throw new DOMException('denied', 'NotAllowedError') }
  })
  await page.route('**/api/list', route => route.fulfill({ json: { meetings: [], free: 0 } }))
  await page.goto('/src/web/index.html')
  for (const name of [words.settings, words.recordingMode, words.pcmStart]) {
    await page.getByRole('button', { name, exact: true }).click()
  }
  await expect(page.getByRole('alert')).toHaveText(words.pcmPermission)
  await expect(page.getByRole('button', { name: words.pcmStart })).toBeEnabled()
})
