import { expect, test, type Page } from '@playwright/test'
import { messages as w } from '../src/shared/i18n'
import type {} from './harness'

test.setTimeout(120000)

const profile = { meetings: [], free: 2 ** 32,
  models: [{ id: 'asr', role: 'russian', ready: true, languages: ['ru'] }], defaultModel: 'asr' }
const nav = (page: Page, section: string) => page.locator('[data-log="nav.' + section + '"]')
const setting = (page: Page, name: string) => page.locator('[data-log="settings.' + name + '"]')
const button = (page: Page, name: string) => page.getByRole('button', { name, exact: true })

async function browserApp(page: Page) {
  await page.addInitScript(() => { localStorage.setItem('language', 'en') })
  await page.goto('/src/web/index.html')
  await nav(page, 'calendar').waitFor()
}

test('desktop and browser expose each workspace and every settings destination', async ({ page, context }) => {
  const desktop = await context.newPage()
  await desktop.goto('/tests/harness.html')
  await desktop.evaluate(() => window.testHarness.render('App'))
  const errors: string[] = []
  for (const client of [desktop, page]) client.on('pageerror', err => errors.push(err.message))
  await page.route('**/api/**', route => {
    const action = new URL(route.request().url()).pathname.slice(5)
    const data = { list: profile, people: [], summarySettings: { agents: [], prompts: [], harnesses: [] } }
    return route.fulfill({ json: data[action as keyof typeof data] ?? [] })
  })
  await browserApp(page)
  const sections = ['calendar', 'inbox', 'library', 'archive', 'people', 'models', 'prompts', 'aiAgents', 'settings']
  const destinations = ['appearance', 'recordingMode', 'transcriptSettings', 'dictationSetup', 'calendars',
    'googleIntegration', 'plugins', 'paths', 'serverSync', 'destinations', 'advancedSettings', 'diagnostics']
  for (const app of [desktop, page]) {
    const web = app === page
    const names = sections.filter(name => !web || name !== 'archive')
    const controls = app.locator('[data-log^="nav."]')
    await expect(controls).toHaveCount(names.length)
    for (const id of names) {
      await nav(app, id).click()
      if (id === 'calendar') await expect(app.getByLabel(w.calendarView)).toBeVisible()
      else if (id !== 'settings') await expect(app.locator('.topbar h1')).toHaveText(w[id as keyof typeof w])
      if (id === 'models') await expect(button(app, w.modelCatalogRefresh)).toBeVisible()
      if (id === 'prompts') await expect(button(app, w.importPromptFolder)).toBeVisible()
      if (id === 'people') await expect(app.getByLabel(w.personSearch)).toBeVisible()
      if (id === 'aiAgents') await expect(button(app, w.addApiAgent)).toBeVisible()
    }
    const expected = destinations.filter(id => !web || !['serverSync', 'advancedSettings', 'transcriptSettings'].includes(id))
    await expect(app.locator('.settings-nav button')).toHaveCount(expected.length)
    for (const id of expected) {
      await setting(app, id).click()
      await expect(app.locator('.topbar h1')).toHaveText(w[id as keyof typeof w])
      const pane = app.locator('.settings-rows')
      await expect(pane).toBeVisible()
      if (id === 'appearance') for (const label of [w.language, w.theme, w.calendarZone]) {
        await expect(pane.getByRole('combobox', { name: label, exact: true })).toBeVisible()
      }
      if (id === 'recordingMode' || id === 'dictationSetup') {
        for (const label of [w.audioInput, w.audioOutput]) await expect(pane.getByLabel(label)).toBeVisible()
        for (const name of [w.audioTestOutput, w.pcmStart]) await expect(button(app, name)).toBeVisible()
      }
      if (id === 'dictationSetup') {
        await expect(pane.getByRole('combobox', { name: w.dictationSpeechLanguage, exact: true })).toBeVisible()
        await expect(pane.getByLabel(w.dictationSignal)).toBeVisible()
        await expect(pane.getByRole('combobox', { name: w.dictationDelivery, exact: true })).toBeVisible()
        await expect(pane.getByLabel(w.dictationButton)).toBeVisible()
        if (web) {
          await pane.getByLabel(w.dictationButton).check()
          await expect(button(app, w.openDictation)).toBeVisible()
        }
        await pane.getByText(w.dictationDictionary, { exact: true }).click()
        await expect(pane.getByLabel(w.dictationDictionary)).toBeVisible()
      }
      if (id === 'transcriptSettings' || (web && id === 'recordingMode')) {
        if (web) await pane.getByText(w.transcriptionDefaults).click()
        await expect(pane.getByRole('combobox', { name: w.model, exact: true })).toBeVisible()
        await expect(pane.getByLabel(web ? w.archiveShare : w.callDiarize)).toBeVisible()
      }
      if (id === 'calendars') await expect(pane.getByLabel(w.calendarPoll)).toBeVisible()
      if (id === 'googleIntegration') await expect(button(app, w.addGoogleAccount)).toBeVisible()
      if (id === 'advancedSettings' || (web && id === 'googleIntegration')) {
        await expect(pane.getByText(w.googleClientSettings, { exact: true })).toBeVisible()
      }
      if (id === 'plugins') await expect(button(app, w.installStudioPlugin)).toBeVisible()
      if (id === 'paths') {
        await expect(pane.getByText(web ? w.processingAddress : w.meetingFilesFolder, { exact: true })).toBeVisible()
      }
      if (id === 'destinations') await expect(pane.getByLabel(w.fileType)).toBeVisible()
      if (id === 'serverSync') await expect(pane.getByLabel(w.processingMode)).toBeVisible()
      if (id === 'diagnostics') {
        await expect(pane.getByLabel(w.dictationTrace)).toBeVisible()
        await expect(button(app, w.copyLogs)).toBeVisible()
        await button(app, w.showLogs).click()
        await expect(pane.getByRole('combobox')).toBeVisible()
      }
    }
  }
  expect(errors).toEqual([])
})

test('technical journal includes controls, stages, failures and duration but no form contents', async ({ page }) => {
  await page.route('**/api/list', route => route.fulfill({ json: profile }))
  await page.route('**/api/summarySettings', route => route.fulfill({ json: { agents: [], prompts: [] } }))
  await page.route('**/api/diagnostics', route => route.fulfill({ json: Array.from({ length: 110 }, (_, i) => ({
    source: 'system', time: new Date(Date.now() - 100000 - i).toISOString(), level: i === 0 ? 'error' : 'info',
    event: i === 0 ? 'jobFailed' : 'jobStage', details: { stage: 'diarize', durationMs: 120 }
  })) }))
  await browserApp(page)
  await nav(page, 'settings').click()
  await setting(page, 'dictationSetup').click()
  await page.getByText(w.dictationDictionary, { exact: true }).click()
  await page.getByLabel(w.dictationDictionary).fill('private-test-phrase')
  await page.getByLabel(w.dictationDictionary).blur()
  await page.reload()
  await nav(page, 'settings').click()
  await setting(page, 'diagnostics').click()
  await button(page, w.showLogs).click()
  const list = page.locator('.log-list')
  await expect(list.locator('details')).toHaveCount(100)
  await list.getByRole('button', { name: new RegExp(w.logMore) }).click()
  await expect(list.locator('details').nth(110)).toBeAttached()
  const filter = page.locator('.diagnostics select')
  await filter.selectOption('ui')
  await expect(list).toContainText('settings.dictationSetup')
  await expect(list).not.toContainText('jobFailed')
  await filter.selectOption('error')
  await expect(list).toContainText('jobFailed')
  await expect(list).toContainText('diarize')
  await expect(list).toContainText('120 ms')
  await filter.selectOption('system')
  await expect(list).not.toContainText('nav.settings')
  const rows = await page.evaluate(() => JSON.parse(sessionStorage.getItem('studio.diagnostics') ?? '[]'))
  expect(JSON.stringify(rows)).not.toContain('private-test-phrase')
  expect(rows.filter((item: { event: string }) => item.event === 'list')).toHaveLength(2)
})

test('the library menu opens editable metadata, tags, export, summaries and the confirmation dialog', async ({ page }) => {
  const item = { id: 'a'.repeat(32), state: 'ready', title: 'Test meeting', tags: ['Review'],
    started: new Date().toISOString(), revision: 5, model: 'asr', audio: '', original: '', summary: 'Draft',
    duration: 8, segments: [{ start: 1, end: 4, speaker: 'A', text: 'sample' }] }
  let sent: Record<string, unknown> | undefined
  await page.route('**/api/**', route => {
    const action = new URL(route.request().url()).pathname.slice(5)
    if (action === 'summarize') sent = route.request().postDataJSON()
    const data = { list: { ...profile, meetings: [item] }, people: [], get: item,
      summarize: { ...item, summary: 'Completed fixture' },
      summarySettings: { prompts: [], agents: [{ id: 'one', name: 'Demo', kind: 'api' },
        { id: 'two', name: 'Second', kind: 'api' }], default_agent: 'one' } }
    return route.fulfill({ json: data[action as keyof typeof data] ?? [] })
  })
  await browserApp(page)
  await nav(page, 'library').click()
  async function choose(name: string) {
    await button(page, w.rowActions).click()
    await page.getByRole('menuitem', { name, exact: true }).click()
  }
  await choose(w.renameRecording)
  await expect(page.getByLabel(w.title, { exact: true })).toHaveValue(item.title)
  await button(page, w.cancel).click()
  await choose(w.editRecordingTags)
  await expect(page.getByRole('dialog')).toBeVisible()
  await page.keyboard.press('Escape')
  await choose(w.exportFiles)
  await expect(button(page, w.archiveResults)).toHaveAttribute('aria-pressed', 'true')
  await choose(w.sendSummary)
  const dialog = page.getByRole('dialog')
  await dialog.getByLabel(w.chooseAgent).selectOption('two')
  await dialog.getByLabel(w.summaryComment).fill('Only decisions')
  expect(sent).toBeUndefined()
  await button(page, w.summarySend).click()
  await expect(page.getByText('Completed fixture')).toBeVisible()
  expect(sent).toMatchObject({ agent_id: 'two', id: item.id, revision: 5, comment: 'Only decisions' })
  await choose(w.deleteRecording)
  await expect(dialog.getByText(w.archiveTrashHint)).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(page.locator('.record-row')).toHaveCount(1)
})

test('web prompt folder import skips hidden, unrelated, nested and duplicate files', async ({ page }) => {
  const prompts: { id: string; name: string; body: string }[] = []
  await page.route('**/api/list', route => route.fulfill({ json: profile }))
  await page.route('**/api/summarySettings', route => route.fulfill({ json: { prompts, agents: [] } }))
  await page.route('**/api/saveSummaryPrompt', route => {
    const item = { ...route.request().postDataJSON(), id: 'saved' }
    prompts.push(item)
    return route.fulfill({ json: item })
  })
  await browserApp(page)
  await nav(page, 'prompts').click()
  await page.evaluate(() => {
    HTMLInputElement.prototype.click = function () {
      if (!this.webkitdirectory) throw new Error('Expected explicit folder selection')
      const paths = ['Reports/Decisions.md', 'Reports/.private.txt', 'Reports/notes.pdf', 'Reports/sub/Other.md']
      const files = paths.map(path => {
        const file = new File(['Focus on decisions'], path.split('/').at(-1)!)
        Object.defineProperty(file, 'webkitRelativePath', { value: path })
        return file
      })
      Object.defineProperty(this, 'files', { value: files })
      this.dispatchEvent(new Event('change'))
    }
  })
  await button(page, w.importPromptFolder).click()
  await expect(page.getByRole('button', { name: 'Decisions' })).toBeVisible()
  await button(page, w.importPromptFolder).click()
  await expect(page.getByText(w.skippedPrompts.replace('{count}', '1'), { exact: false })).toBeVisible()
  expect(prompts).toEqual([{ id: 'saved', name: 'Decisions', body: 'Focus on decisions' }])
})

test('web edits tag names and colors, and merges two ready recordings in the requested order', async ({ page }) => {
  const first = { id: 'a'.repeat(32), state: 'ready', title: 'Part A', revision: 2, tags: ['Team'],
    started: new Date().toISOString(), model: 'asr', audio: 'f'.repeat(64), duration: 1, summary: '',
    segments: [{ start: 0, end: 1, speaker: 'A', text: 'Greeting' }] }
  const second = { ...first, id: 'b'.repeat(32), title: 'Part B', revision: 4, tags: [] }
  const rows = [first, second]
  const tagState = { events: {}, colors: {}, version: 0 }
  let merged: unknown
  await page.route('**/media/**', route => route.fulfill({ contentType: 'audio/wav', body: '' }))
  await page.route('**/api/**', route => {
    const action = new URL(route.request().url()).pathname.slice(5)
    const args = route.request().postDataJSON()
    if (action === 'setTagColor') {
      expect(args).toEqual({ tag: 'Team', color: 'sage', version: 0 })
      tagState.colors = { team: 'sage' }
      tagState.version++
    }
    if (action === 'renameRecordingTag') {
      expect(args).toEqual({ old: 'Team', new: 'Team A', version: 1 })
      tagState.colors = { 'team a': 'sage' }
      tagState.version++
      first.tags = ['Team A']
      first.revision++
    }
    if (action === 'mergeRecordings') {
      merged = args
      rows.push({ ...first, id: 'c'.repeat(32), title: args.title, revision: 1 })
      return route.fulfill({ json: { id: rows.at(-1)!.id } })
    }
    const data = { list: { ...profile, meetings: rows, tagState }, get: rows.find(item => item.id === args.id),
      people: [], summarySettings: { prompts: [], agents: [] } }
    return route.fulfill({ json: data[action as keyof typeof data] ?? {} })
  })
  await browserApp(page)
  await nav(page, 'library').click()
  await page.locator('.record-row').first().click()
  await button(page, 'Team').click()
  await button(page, w.tagSage).click()
  await expect(button(page, 'Team')).toHaveAttribute('data-color', 'sage')
  await button(page, w.editRecordingTags).click()
  await button(page, w.editTag + ' · Team').click()
  await page.getByLabel(w.newTagName).fill('Team A')
  await button(page, w.renameTag).click()
  await expect(page.getByRole('checkbox', { name: 'Team A' })).toBeChecked()
  await page.keyboard.press('Escape')
  await expect(button(page, 'Team A')).toHaveAttribute('data-color', 'sage')
  await button(page, w.rowActions).first().click()
  await page.getByRole('menuitem', { name: w.mergeRecordings }).click()
  await page.getByLabel(w.mergeSecondPart).selectOption(second.id)
  await button(page, w.swapMergeOrder).click()
  await page.getByRole('dialog').getByLabel(w.title, { exact: true }).fill('Combined')
  await button(page, w.mergeRecordings).click()
  await expect(page.getByRole('heading', { name: 'Combined' })).toBeVisible()
  expect(merged).toEqual({ ids: [second.id, first.id], revisions: [4, 3], title: 'Combined' })
  await expect(page.locator('.record-row')).toHaveCount(3)
})
