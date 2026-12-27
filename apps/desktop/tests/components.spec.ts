import { expect, test, type Page } from '@playwright/test'
import { messages as words } from '../src/shared/i18n'
import { job, meeting, pendingJob, pluginCalendar, pluginPath, rejectedPluginPath } from './desktopFixture'
import type {} from './harness'

const covered: string[] = []
function component(name: string, assertion: (page: Page) => Promise<void>) {
  covered.push(name)
  // Cold Vite imports on Windows can exceed the test budget before the first assertion.
  const mounted = test.extend<{ componentPage: Page }>({
    componentPage: [async ({ page }, use) => {
      await page.goto('/tests/harness.html')
      await page.evaluate((name) => window.testHarness.render(name), name)
      await use(page)
    }, { timeout: 120_000 }],
  })
  mounted(name, ({ componentPage }) => assertion(componentPage))
}
function button(page: Page, name: string | RegExp) { return page.getByRole('button', { name, exact: typeof name === 'string' }) }
function call(page: Page, name: string) {
  return page.evaluate((name) => window.testHarness.calls.find((entry) => entry.name === name), name)
}

component('MergeDialog', async page => {
  await page.getByLabel(words.mergeSecondPart).selectOption('second')
  await button(page, words.swapMergeOrder).click()
  await expect(page.locator('ol li').first()).toHaveText('Second')
  await button(page, words.mergeRecordings).click()
  expect((await call(page, 'merged'))?.fields).toEqual({ value: ['second', job.id] })
})

component('Button', async (page) => {
  await button(page, 'Run').click()
  expect(await call(page, 'clicked')).toBeDefined()
})

component('CalendarPluginsSettings', async (page) => {
  await expect(button(page, words.installStudioPlugin)).toHaveCount(0)
  await button(page, words.calendarAddAccount + ' · Fixture Calendar').click()
  await expect(page.getByLabel(words.calendarAccessToken)).toBeVisible()
})

component('PluginInstaller', async (page) => {
  const preview = page.getByRole('dialog', { name: words.pluginReview })
  await expect(preview).toContainText('https://caldav.example.test')
  await preview.getByText(words.pluginContents, { exact: true }).click()
  await button(page, words.pluginOpenManifest).click()
  await expect(preview.getByRole('textbox', { name: 'manifest.json' })).toHaveValue(/"type": "calendar"/)
  await button(page, words.pluginShowImports).click()
  await expect(preview.getByRole('textbox', { name: 'connector.wasm' })).toHaveValue('extism:host/user · calendar_http')
  await button(page, words.pluginInstallConfirm).click()
  expect((await call(page, 'pluginConfirmed'))?.fields).toEqual({ value: false })
})

component('PluginsSettings', async (page) => {
  const browse = button(page, words.installStudioPlugin)
  const preview = page.getByRole('dialog', { name: words.pluginReview })
  await expect(page.getByRole('region', { name: words.aiAgents }).getByRole('button', { name: words.pluginActions + ' · Codex' })).toBeVisible()
  await page.evaluate(() => { window.testHarness.calendarPluginPicker.path = 'C:/fixture/damaged.stplug' })
  await browse.click()
  await expect(page.getByRole('alert')).toHaveText('Invalid Studio plugin file.')
  await expect(preview).toBeHidden()
  expect(await call(page, 'installStudioPlugin')).toBeUndefined()

  await page.evaluate((path) => { window.testHarness.calendarPluginPicker.path = path }, rejectedPluginPath)
  await browse.click()
  await expect(preview.getByRole('alert')).toHaveText(words.pluginWasmImports)
  await expect(preview.getByRole('button', { name: words.pluginInstallConfirm })).toBeDisabled()
  await preview.getByText(words.pluginContents, { exact: true }).click()
  await preview.getByRole('button', { name: words.pluginShowImports }).click()
  await expect(preview.getByRole('textbox', { name: 'connector.wasm' })).toHaveValue(/path_open/)
  await preview.getByRole('button', { name: words.cancel }).click()
  expect(await call(page, 'installStudioPlugin')).toBeUndefined()

  await page.evaluate((path) => { window.testHarness.calendarPluginPicker.path = path }, pluginPath)
  await browse.click()
  await expect(preview).toContainText('Fixture Calendar')
  await preview.getByRole('button', { name: words.pluginInstallConfirm }).click()
  await expect(preview).toBeHidden()
  await expect(page.getByRole('status')).toHaveText('Installed Fixture Calendar')
  expect((await call(page, 'installStudioPlugin'))?.fields).toEqual({ digest: 'fixture-calendar', approve: false })
})

component('CalendarEventDialog', async (page) => {
  const dialog = page.getByRole('dialog', { name: words.copyCalendarEvent })
  await expect(dialog.getByLabel(words.calendarEventTitle)).toHaveValue(meeting.title)
  await expect(button(page, words.save)).toBeDisabled()
  await dialog.getByLabel(words.calendars).selectOption({ label: pluginCalendar.name + ' · Fixture Calendar · owner@example.test' })
  await button(page, words.save).click()
  expect((await call(page, 'calendarWrite'))?.fields).toMatchObject({
    action: 'create', original: meeting.id, account: pluginCalendar.account, calendar: pluginCalendar.id,
    values: { summary: meeting.title, location: meeting.meeting_url },
  })
  expect(await call(page, 'calendarSaved')).toBeDefined()
})

component('StoryButton', async (page) => {
  await expect(button(page, 'Unavailable')).toBeDisabled()
})

component('FloatingWidgetButton', async (page) => {
  await button(page, 'Floating action').hover()
  await button(page, 'Expand floating widget').click()
  await button(page, 'Floating action').hover()
  await button(page, 'Close floating widget').click()
  expect(await call(page, 'floatingExpand')).toBeDefined()
  expect(await call(page, 'floatingClose')).toBeDefined()
})

component('RichMarkdownEditor', async (page) => {
  await expect(page.getByRole('table')).toContainText('Ship on Tuesday')
  await page.getByRole('checkbox', { name: 'Check delivery' }).click()
  expect((await call(page, 'richEdit'))?.fields?.value).toContain('- [x] Check delivery')
  const editor = page.getByRole('textbox', { name: words.editAgenda })
  const task = editor.locator('li.task').filter({ hasText: 'Check delivery' })
  await task.click()
  await page.keyboard.press('End')
  await page.keyboard.press('Enter')
  await page.keyboard.insertText('Follow up')
  await expect(editor.getByRole('checkbox', { name: 'Follow up' })).not.toBeChecked()
  await page.keyboard.press('Enter')
  await page.keyboard.press('Enter')
  await button(page, words.insertBulletedList).click()
  await page.keyboard.insertText('First point')
  await page.keyboard.press('Enter')
  await page.keyboard.insertText('Second point')
  await expect(editor.locator('ul').filter({ hasText: 'First point' }).locator(':scope > li:not(.task)')).toHaveCount(2)
  await page.keyboard.press('Enter')
  await page.keyboard.press('Enter')
  await button(page, words.insertNumberedList).click()
  await page.keyboard.insertText('First step')
  await page.keyboard.press('Enter')
  await page.keyboard.insertText('Second step')
  await expect(editor.locator('ol').filter({ hasText: 'First step' }).locator('li')).toHaveCount(2)
  await page.getByRole('cell', { name: 'Ship on Tuesday' }).click()
  await button(page, words.addTableColumn).click()
  await page.keyboard.insertText('Owner')
  await expect(page.getByRole('cell', { name: 'Owner' })).toBeVisible()
  await button(page, words.addTableRow).click()
  await expect(page.getByRole('row')).toHaveCount(3)
  const markdown = await page.evaluate(() => window.testHarness.calls.filter((entry) => entry.name === 'richEdit').at(-1)?.fields?.value)
  expect(markdown).toContain('1. First step\n2. Second step')
  expect(markdown).toContain('- [ ] Follow up')
  expect(markdown).toContain('| Ship on Tuesday | Owner | Alex |')
  await button(page, 'Markdown').click()
  await expect(page.getByRole('textbox', { name: words.editAgenda })).toHaveValue(/Launch decisions/)
})

component('AgendaDocument', async (page) => {
  await page.getByRole('checkbox', { name: 'Check delivery' }).click()
  await expect(page.getByRole('status')).toHaveText(words.meetingAgendaSaved)
  await button(page, words.downloadAgenda).click()
  expect((await call(page, 'agendaSave'))?.fields?.value).toContain('- [x] Check delivery')
  expect(await call(page, 'agendaDownload')).toBeDefined()
  await button(page, words.hideMeetingAgenda).click()
  expect(await call(page, 'agendaCollapse')).toBeDefined()
})

component('LiveTranscript', async (page) => {
  await button(page, '00:54–00:57').click()
  await expect(page.getByRole('article').filter({ hasText: 'Fixture confirmed text' })).toBeFocused()
  await expect(page.getByText(words.meetingLiveLag)).toBeVisible()
  await button(page, words.meetingBackToLive).click()
  await expect(button(page, '00:54–00:57')).toHaveAttribute('aria-pressed', 'false')
  await button(page, words.hideMeetingLive).click()
  expect(await call(page, 'liveCollapse')).toBeDefined()
})

component('MeetingWidget', async (page) => {
  await button(page, words.meetingPanel).click()
  await expect(button(page, words.stopRecording)).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Discuss the launch' })).toBeVisible()
  await button(page, words.hideMeetingAgenda).click()
  await expect(page.getByText('Fixture draft text')).toBeVisible()
  await button(page, words.showMeetingAgenda).click()
  await button(page, words.hideMeetingLive).click()
  await expect(page.getByRole('heading', { name: 'Discuss the launch' })).toBeVisible()
  await expect(page.getByText('Fixture draft text')).toBeHidden()
  await button(page, words.showMeetingLive).click()
  await expect(page.getByText('Fixture draft text')).toBeVisible()
  await button(page, words.hideMeetingAgenda).click()
  await button(page, words.hideMeetingLive).click()
  await expect(page.getByRole('region', { name: words.meetingPanel, exact: true })).toBeHidden()
  await expect(button(page, words.close)).toBeVisible()
  await button(page, words.meetingPanel).click()
  await expect(page.getByRole('heading', { name: 'Discuss the launch' })).toBeVisible()
  await expect(page.getByText('Fixture draft text')).toBeVisible()
})

component('ActionMenu', async (page) => {
  await button(page, 'Test actions').press('ArrowDown')
  await expect(page.getByRole('menuitem', { name: 'Save' })).toBeFocused()
  await page.keyboard.press('ArrowDown')
  await expect(page.getByRole('menuitem', { name: 'Close' })).toBeFocused()
  await page.keyboard.press('Escape')
  await expect(page.getByRole('menu')).toBeHidden()
})

component('CallStatus', async (page) => {
  const dialog = page.getByRole('dialog', { name: words.callRecordTitle })
  await expect(dialog).toContainText(`Google Meet · ${words.callStarted}`)
  await expect(dialog.getByRole('button', { name: words.startRecording, exact: true })).toBeDisabled()
  await dialog.getByRole('combobox', { name: words.callPickMeeting }).selectOption('daily-second')
  await dialog.getByRole('button', { name: words.startRecording, exact: true }).click()
  expect((await call(page, 'startCall'))?.fields?.value).toEqual({ call: 'call-one', event: 'daily-second' })
  await expect(dialog).toContainText('Zoom')
  await dialog.getByRole('button', { name: words.callRecordWithoutEvent }).click()
  expect(await page.evaluate(() => window.testHarness.calls.at(-1)?.fields?.value)).toEqual({ call: 'unlinked', event: '' })
  await expect(dialog).toBeHidden()
})

component('CalendarDriveSettings', async (page) => {
  await page.getByLabel(words.calendarDrive).selectOption({ label: 'Synthetic QA · other@example.test' })
  await expect(button(page, words.save)).toBeDisabled()
  await page.getByRole('checkbox', { name: words.transcript }).check()
  await button(page, words.save).click()
  expect((await call(page, 'calendarDrive'))?.fields?.value).toEqual({ folder: 'test-drive', kinds: ['transcript'] })
})

component('MeetingTimeline', async (page) => {
  await button(page, /01:01$/).click()
  expect((await call(page, 'seekMark'))?.fields?.value).toBe(61)
})

component('MeetingPanel', async (page) => {
  await expect(page.getByText(words.captureMicrophone)).toBeVisible()
  await expect(page.getByText('Fixture draft text')).toHaveCount(0)
  await button(page, words.markMoment).click()
  expect((await call(page, 'savePanel'))?.fields?.value).toMatchObject({ action: 'mark' })
  await button(page, words.meetingPanel).click()
  await expect(button(page, words.nextAgendaItem)).toBeVisible()
  await expect(page.getByText('Blockers')).toBeVisible()
  await expect(page.getByText(words.meetingLiveLag)).toBeVisible()
  await expect(page.getByText('Fixture draft text')).toBeVisible()
  await expect(page.getByText(words.liveDraft)).toBeVisible()
  await button(page, words.editAgenda).click()
  await expect(page.getByLabel(words.agendaItem).first()).toHaveValue('Updates')
  await button(page, words.meetingNotes).click()
  await expect(page.getByLabel(words.meetingNote)).toBeVisible()
  await expect(page.getByText('Fixture draft text')).toBeVisible()
})

component('CalendarSyncStatus', async (page) => {
  await expect(page.getByRole('status')).toHaveText(words.calendarAccessRequired)
  await expect(page.getByText(words.calendarLastSynced)).toBeHidden()
  await expect(button(page, words.retry)).toHaveCount(0)
  await page.getByText(words.calendarSyncDetails, { exact: true }).click()
  await expect(page.getByText(words.calendarLastSynced)).toBeVisible()
  await button(page, words.googleSignInAgain).click()
  expect((await call(page, 'signIn'))?.fields?.value).toBe('1')
})

component('Modal', async (page) => {
  await expect(page.getByRole('dialog', { name: 'Test dialog' })).toContainText('Dialog body')
  await page.keyboard.press('Escape')
  expect(await call(page, 'closed')).toBeDefined()
})

component('Markdown', async (page) => {
  await expect(page.getByRole('cell', { name: 'Ship on Tuesday' })).toBeVisible()
  await expect(page.locator('.markdown a').filter({ hasText: 'Invalid' })).not.toHaveAttribute('href')
  await expect(page.locator('.markdown script, .markdown img')).toHaveCount(0)
  await page.getByRole('link', { name: 'Open' }).click()
  expect(await call(page, 'openLink')).toEqual({ name: 'openLink', fields: { url: 'https://docs.example.test/page' } })
})

component('MarkdownEditor', async (page) => {
  await expect(page.getByRole('heading', { name: 'Existing markup' })).toBeVisible()
  await button(page, words.markdownSource).click()
  const input = page.getByRole('textbox', { name: words.promptText })
  await input.fill('')
  await button(page, words.insertTable).click()
  await expect(input).toHaveValue(/\| --- \| --- \|/)
  await input.fill('| Decision |\n| --- |\n| Ship |')
  await button(page, words.markdownPreview).click()
  await expect(page.getByRole('cell', { name: 'Ship' })).toBeVisible()
  await button(page, words.markdownSource).click()
  await expect(input).toHaveValue(/\| Ship \|/)
})

component('AudioPlayer', async (page) => {
  await expect.poll(() => call(page, 'audio-error')).toBeDefined()
  await expect(page.locator('audio')).toHaveAttribute('src', '/missing.wav')
})

component('AudioPreview', async (page) => {
  await button(page, words.previewAudio).click()
  await expect(page.getByRole('alert')).toHaveText(words.playerError)
  await expect(button(page, words.previewAudio)).toBeEnabled()
  expect(await call(page, 'preview')).toEqual({ name: 'preview', fields: { id: pendingJob.id, track: 2 } })
})

component('CalendarFrame', async (page) => {
  await expect(page.getByRole('dialog', { name: meeting.title })).toContainText('Meeting details')
  await page.keyboard.press('Escape')
  expect(await call(page, 'close')).toBeTruthy()
})

component('CalendarGrid', async (page) => {
  await expect(page.locator('.week-heading b')).toHaveCount(7)
  await page.getByText(meeting.title, { exact: true }).click()
  expect(await call(page, 'select')).toMatchObject({ fields: { value: { id: meeting.id } } })
})

component('WorkspaceActions', async (page) => {
  await button(page, words.workspaceActions).click()
  await expect(page.getByRole('menuitem')).toHaveText([words.importMedia, words.startDictation, words.refreshCalendar])
  await page.getByRole('menuitem', { name: words.startDictation }).click()
  expect(await call(page, 'dictation')).toBeDefined()
})

component('CalendarOverlapList', async (page) => {
  await expect(page.getByText(words.overlapSharedTime, { exact: false })).toBeVisible()
  await page.getByRole('button', { name: /Other meeting/ }).click()
  expect(await call(page, 'overlapMeeting')).toMatchObject({ fields: { value: { id: 'other-meeting' } } })
})

component('MeetingAbout', async (page) => {
  await expect(page.getByText('Fourth attendee')).toBeHidden()
  await button(page, words.showAllAttendees).click()
  await expect(page.getByText('Fourth attendee')).toBeVisible()
  await button(page, words.showFullDescription).click()
  await expect(button(page, words.collapseDescription)).toHaveAttribute('aria-expanded', 'true')
})

component('MeetingMaterialRow', async (page) => {
  await button(page, words.transcript).click()
  expect(await call(page, 'openMaterial')).toBeDefined()
})

component('MeetingMaterials', async (page) => {
  await expect(page.getByRole('button', { name: words.summaryTask })).toBeVisible()
  await page.getByRole('button', { name: new RegExp(words.recording) }).filter({ hasText: '1:02:05' }).click()
  expect(await call(page, 'openMaterial')).toMatchObject({ fields: { value: { id: job.id } } })
  await expect(page.getByRole('button', { name: words.addMeetingMaterial })).toBeHidden()
})

component('MeetingPresentation', async (page) => {
  await expect(page.getByRole('dialog', { name: 'Meeting presentation' }).getByText('Meeting body')).toBeVisible()
  await page.keyboard.press('Escape')
  expect(await call(page, 'closed')).toBeDefined()
})

component('StoryCalendar', async (page) => {
  await expect(page.getByRole('table', { name: 'November 2026' })).toBeVisible()
  const card = page.getByTitle(/Weekly planning\s+Product · Google Calendar$/)
  await expect(card).toBeVisible()
})

component('MiniCalendar', async (page) => {
  await button(page, 'November 24, 2026').click()
  expect(await call(page, 'date')).toMatchObject({ fields: { value: 24 } })
})

component('MeetingDetails', async (page) => {
  await expect(page.getByText('Discuss the launch')).toBeVisible()
  await expect(page.getByRole('group', { name: words.calendarEventSource })).toHaveText('Release calendar')
  await expect(page.getByText('Alex', { exact: true })).toBeVisible()
  await expect(page.getByText('Release', { exact: true })).toBeVisible()
  await expect(button(page, words.editCalendarEvent)).toHaveCount(0)
  await expect(button(page, words.deleteCalendarEvent)).toHaveCount(0)
  await button(page, words.meetingActions).click()
  const actions = page.getByRole('menu', { name: words.meetingActions })
  await expect(actions.getByRole('separator')).toBeVisible()
  await actions.getByRole('menuitem', { name: words.editCalendarEvent }).click()
  expect(await call(page, 'editEvent')).toBeDefined()
  await button(page, words.joinGoogleMeet).click()
  expect(await call(page, 'openLink')).toMatchObject({ fields: { url: 'https://meet.google.com/abc-defg-hij' } })
  await button(page, words.goToLibraryRecording).click()
  expect(await call(page, 'openRecording')).toMatchObject({ fields: { value: { id: job.id } } })
})

component('MeetingSource', async (page) => {
  await page.setViewportSize({ width: 320, height: 500 })
  const source = page.getByRole('group', { name: words.calendarEventSource })
  await expect(source).toHaveText('Release calendar · Bitrix24 Calendar')
  await expect(source).toHaveAttribute('title', 'work@example.test')
  await expect(source.getByRole('combobox')).toHaveCount(0)
  expect(await source.evaluate((row) => row.scrollWidth)).toBeLessThanOrEqual(320)
})

component('RecordingActions', async (page) => {
  await button(page, words.rowActions).press('ArrowDown')
  await expect(page.getByRole('menuitem')).toHaveText([
    words.showLinkedMeeting, words.changeCalendarEvent, words.renameRecording, words.exportFiles, words.editRecordingTags, words.deleteTranscript,
  ])
  await page.getByRole('menuitem', { name: words.changeCalendarEvent }).click()
  expect(await call(page, 'editAssociation')).toBeDefined()
  await button(page, words.rowActions).click()
  await page.getByRole('menuitem', { name: words.exportFiles }).click()
  expect(await call(page, 'exportFiles')).toBeDefined()
})

component('RecordingMeta', async (page) => {
  await expect(page.getByText('sample.flac')).toBeVisible()
  await expect(page.getByText('1:02:05')).toBeVisible()
  await expect(page.getByText(/Release calendar/)).toBeVisible()
  await expect(page.getByText('/test/meeting-summary.md')).toBeVisible()
  await button(page, words.revealSummary).click()
  expect(await call(page, 'reveal')).toMatchObject({ fields: { value: 'summary' } })
  await button(page, meeting.title).click()
  expect(await call(page, 'meeting')).toMatchObject({ fields: { value: { id: meeting.id } } })
})

component('RecordingList', async (page) => {
  const search = page.getByLabel(words.searchTitle)
  await expect(page.getByText('Listed meeting')).toBeVisible()
  await search.fill('unmatched-title')
  await expect(page.getByText(words.noArchive, { exact: true })).toBeVisible()
  await search.fill(job.title)
  await expect(page.getByText('Listed meeting')).toBeVisible()
})

component('RecordingRow', async (page) => {
  await page.getByRole('button', { name: /Launch recording/ }).click()
  expect(await call(page, 'selected')).toBeDefined()
  await button(page, words.rowActions).click()
  await page.getByRole('menuitem', { name: words.exportFiles }).click()
  expect(await call(page, 'exportFiles')).toBeDefined()
})

component('InboxDetails', async (page) => {
  await expect(page.getByRole('heading', { name: pendingJob.title })).toBeVisible()
  await expect(page.getByText('42%')).toBeVisible()
  await expect(page.getByRole('progressbar', { name: words.diarization })).toHaveAttribute('value', '0.42')
  await expect(page.getByText(words.noLinkedEvent)).toBeVisible()
  await button(page, words.rowActions).click()
  await page.getByRole('menuitem', { name: words.transcribe }).click()
  expect(await call(page, 'transcribe')).toBeDefined()
})

component('RecordingCard', async (page) => {
  await page.getByLabel(words.pickEvent).selectOption(meeting.id)
  await button(page, words.transcribe).click()
  expect(await call(page, 'accept')).toMatchObject({
    fields: { value: { event_key: meeting.id, title: meeting.title, attendees: ['Alex'] } },
  })
})

component('SummaryCard', async (page) => {
  await expect(page.getByRole('heading', { name: 'Launch decisions' })).toBeVisible()
  await expect(page.getByRole('cell', { name: 'Alex' })).toBeVisible()
  await button(page, words.openSummary).click()
  expect(await call(page, 'open')).toBeDefined()
})

component('SummaryDialog', async (page) => {
  await expect(page.getByLabel(words.chooseAgent).locator('option:checked')).toHaveText('Codex · GPT-5.4 · High · Default')
  await page.getByLabel(words.summaryPrompt).selectOption('custom')
  await page.getByRole('textbox', { name: words.promptText, exact: true }).fill('Only decisions')
  await page.getByLabel(words.summaryComment).fill('Include owners')
  await button(page, words.summarySend).click()
  expect(await call(page, 'summarize')).toEqual({
    name: 'summarize',
    fields: { id: job.id, agent_id: 'cli:codex', prompt_id: '', prompt: 'Only decisions', comment: 'Include owners' },
  })
})

component('TranscriptView', async (page) => {
  await expect(page.getByRole('tab', { name: words.meetingDetailsTab })).toHaveAttribute('aria-selected', 'true')
  await expect(page.getByText('Ship on Tuesday.', { exact: true })).toBeHidden()
  await page.getByRole('tab', { name: words.transcript, exact: true }).click()
  await expect(page.getByText('Ship on Tuesday.', { exact: true })).toBeVisible()
  await page.getByRole('tab', { name: words.summaryTask }).click()
  await page.getByRole('button', { name: words.sendSummary }).click()
  expect(await call(page, 'summarize')).toBeDefined()
})

component('TagChip', async (page) => {
  await expect(page.getByText('Release', { exact: true })).toHaveAttribute('data-color', 'sage')
})

component('TagPicker', async (page) => {
  const trigger = button(page, words.filterByTags)
  await trigger.evaluate((element) => {
    const button = element as HTMLButtonElement
    button.focus()
    button.click()
    const input = button.popoverTargetElement?.querySelector('input')
    if (!input) throw new Error('Tag picker search field is missing')
    input.value = 'rele'
    input.dispatchEvent(new Event('input', { bubbles: true }))
  })
  const search = page.getByRole('searchbox', { name: words.findTag })
  await expect(search).toBeFocused()
  await expect(search).toHaveValue('rele')
  await expect(page.getByRole('checkbox', { name: 'Offline' })).toHaveCount(0)
  await search.press('ArrowDown')
  await expect(page.getByRole('checkbox', { name: 'Release' })).toBeFocused()
  await page.keyboard.press('Space')
  expect(await call(page, 'filterTags')).toMatchObject({ fields: { value: ['Offline', 'Release'] } })
  await page.keyboard.press('Escape')
  await expect(trigger).toBeFocused()
})

component('RecordingTags', async (page) => {
  await button(page, 'Release').click()
  const palette = page.getByRole('dialog', { name: words.tagColor + ' · Release' })
  await palette.getByRole('button', { name: words.tagLilac }).click()
  expect(await call(page, 'tagColor')).toMatchObject({ fields: { value: 'Release' } })
  await expect(palette).toBeHidden()
})

component('RecordingTabs', async (page) => {
  await page.getByRole('tab', { name: words.meetingDetailsTab }).press('End')
  await expect(page.getByRole('tab', { name: words.libraryFiles })).toBeFocused()
  expect(await call(page, 'tab')).toMatchObject({ fields: { value: 'files' } })
})

component('DriveFolderPicker', async (page) => {
  await button(page, words.driveAllowAllFolders).click()
  expect((await call(page, 'driveAuthorization'))?.fields?.value).toEqual({ account: 'fixture', full: true })
  await page.getByRole('searchbox', { name: words.driveFolderSearch }).fill('weekly')
  await button(page, /Projects \/ Weekly calls/).click()
  await expect(button(page, words.driveUseFolder)).toBeEnabled()
  await button(page, words.driveFolderParent).click()
  await expect(button(page, words.driveUseFolder)).toBeDisabled()
  await page.getByRole('combobox', { name: words.account }).selectOption('backup-drive-account')
  await button(page, /Backup/).click()
  await button(page, words.driveUseFolder).click()
  expect((await call(page, 'driveSelection'))?.fields?.value)
    .toEqual({ account: 'backup-drive-account', folder: 'backup' })
})

component('FileLocationRow', async (page) => {
  await expect(page.getByText('/demo/raw.webm')).toBeVisible()
  await button(page, words.showFileFolder).click()
  expect(await call(page, 'fileFolder')).toBeDefined()
})

component('LibraryFiles', async (page) => {
  await expect(page.getByRole('region', { name: words.onThisComputer }).getByText('/test/launch.md')).toBeVisible()
  await page.getByRole('region', { name: words.drive }).getByRole('button', { name: words.openInDrive }).click()
  expect(await call(page, 'fileLink')).toMatchObject({ fields: { value: 'https://drive.google.com/file/d/report' } })
})

component('TranscriptSegment', async (page) => {
  await button(page, words.editTranscriptText).click()
  await page.getByRole('textbox', { name: words.editTranscriptText }).fill('Ship on Thursday.')
  await button(page, words.save).click()
  expect(await call(page, 'saveText')).toMatchObject({ fields: { value: 'Ship on Thursday.' } })
  await button(page, 'Speaker 1').click()
  const assignment = page.getByRole('dialog', { name: new RegExp(words.onlyThisChunk) })
  await expect(assignment).toBeVisible()
  await assignment.getByRole('button', { name: 'Speaker 2' }).click()
  expect(await call(page, 'assignSpeaker')).toMatchObject({ fields: { value: { speaker_id: 'SPEAKER_01' } } })
})

component('SpeakerPicker', async (page) => {
  await button(page, 'Speaker 1').click()
  const query = page.getByRole('searchbox', { name: words.personSearch })
  await expect(query).toBeFocused()
  await query.fill('maria@example')
  await expect(page.getByRole('button', { name: /Alex/ })).toHaveCount(0)
  await query.press('ArrowDown')
  await expect(page.getByRole('button', { name: /Maria/ })).toBeFocused()
  await page.keyboard.press('Enter')
  await expect(page.getByRole('dialog', { name: words.assignSpeaker })).toBeHidden()
  expect(await call(page, 'assignSpeaker')).toMatchObject({ fields: { value: { person_id: 'maria' } } })
  await expect(button(page, 'Speaker 1')).toBeFocused()
})

component('TranscriptPane', async (page) => {
  await expect(button(page, 'Speaker 2')).toHaveCount(0)
  await expect(button(page, words.expandChunk)).toBeVisible()
  await button(page, words.expandChunk).click()
  await expect(button(page, words.collapseChunk)).toBeVisible()
  await button(page, words.collapseChunk).click()
  await page.getByRole('searchbox', { name: words.findTranscript }).fill('Unique ending')
  await expect(page.getByText('Ship on Tuesday.')).toBeHidden()
  await expect(page.getByText(/Unique ending/).last()).toBeVisible()
  await button(page, words.transcriptBySpeaker).click()
  await button(page, words.speakerGroupsMode).click()
  await expect(page.getByText(words.voiceCount + ' · 2', { exact: true })).toBeVisible()
  await expect(page.getByRole('heading', { name: /Speaker 2/ })).toBeVisible()
    await expect(page.getByText(words.speakerPossibleMatch)).toBeVisible()
    await expect(page.getByText(words.speakerNeedsReview + ' · 1')).toBeVisible()
    await expect(page.getByText(words.unnamedVoices + ' · 1')).toBeVisible()
    await expect(button(page, words.listenProfileClip)).toBeHidden()
    await page.getByText(words.speakerReviewOptions, { exact: true }).click()
    await expect(button(page, words.listenProfileClip)).toBeVisible()
  await button(page, words.confirmSpeakerGroup).click()
  expect((await call(page, 'assignReview'))?.fields?.value).toEqual({ person_id: 'maria' })
  await button(page, words.playChunk + ' · 00:30').click()
  expect(await call(page, 'segmentIndex')).toMatchObject({ fields: { value: 1 } })
})

component('Workspace', async (page) => {
  await expect(page.getByRole('heading', { name: 'Demo week' })).toBeVisible()
  await button(page, words.library).click()
  expect((await call(page, 'go'))?.fields?.value).toBe('library')
})

component('ArchiveDocument', async (page) => {
  await button(page, words.transcriptBySpeaker).click()
  await expect(page.getByText('Hello', { exact: true })).toBeVisible()
  await button(page, words.archiveSummary).click()
  await expect(page.getByText('Notes', { exact: true })).toBeVisible()
})

component('Archive', async (page) => {
  await page.getByRole('button', { name: /Team review/ }).click()
  await expect(page.getByText('Review complete')).toBeVisible()
  await button(page, words.archiveEdit).click()
  await page.getByLabel(words.title, { exact: true }).fill('Updated review')
  await button(page, words.save).click()
  await expect(page.getByRole('heading', { name: 'Updated review' })).toBeVisible()
  await button(page, words.archiveSummary).click()
  await expect(page.getByText('Ready', { exact: true })).toBeVisible()
})

component('ProcessingSettings', async (page) => {
  const mode = page.getByRole('combobox', { name: words.processingMode })
  await expect(page.getByLabel(words.processingAddress)).toBeHidden()
  await mode.selectOption({ label: words.processOnServer })
  await page.getByLabel(words.processingAddress).fill('https://studio.example.org')
  const password = page.getByLabel(words.processingPassword)
  await expect(password).toHaveAttribute('type', 'password')
  await page.getByLabel(words.processingUsername).fill('studio')
  await expect(button(page, words.processingSignIn)).toBeDisabled()
  await password.fill('controlled password')
  await expect(page.getByLabel(words.archiveEnable)).not.toBeChecked()
  await page.getByLabel(words.archiveEnable).check()
  await expect(page.getByLabel(words.processingDays)).toBeHidden()
  await page.getByLabel(words.processingFiles).selectOption({ label: words.processingVideo })
  await expect(page.getByLabel(words.processingDays)).toHaveValue('0')
  await button(page, words.processingSignIn).click()
  await expect(password).toHaveValue('')
  expect((await call(page, 'configureProcessing'))?.fields)
    .toMatchObject({ url: 'https://studio.example.org', username: 'studio', password: 'controlled password',
      video: true, days: 0, live: false, archive: true })
  await mode.selectOption({ label: words.processLocalSync })
  await expect(page.getByText(words.textSyncHint)).toBeVisible()
  await expect(page.getByLabel(words.processingFiles)).toBeHidden()
  await expect(page.getByLabel(words.processingLive)).toBeHidden()
  await password.fill('controlled password')
  await button(page, words.processingSignIn).click()
  expect(await page.evaluate(() => window.testHarness.calls.filter(c => c.name === 'configureProcessing').at(-1)?.fields)).toEqual({
    url: 'https://studio.example.org', username: 'studio', password: 'controlled password',
    archive: true, text_only: true,
  })
  await password.fill('a different password')
  await page.getByLabel(words.processingAddress).fill('https://other.example.org')
  await expect(password).toHaveValue('')
  await expect(button(page, words.processingSignIn)).toBeDisabled()
})

component('Settings', async (page) => {
  await page.getByLabel(words.language).selectOption('ru')
  expect(await call(page, 'preferences')).toMatchObject({ fields: { values: { locale: 'ru' } } })
})

component('AudioDevices', async (page) => {
  await page.getByLabel(words.audioInput).selectOption('mic-usb')
  expect(await call(page, 'saveDevices')).toMatchObject({ fields: { value: { audio_input: 'mic-usb' } } })
  await page.getByLabel(words.audioOutput).selectOption('speaker-usb')
  expect(await page.evaluate(() => window.testHarness.calls.at(-1))).toMatchObject({
    fields: { value: { audio_output: 'speaker-usb' } },
  })
})

component('DictationSettings', async (page) => {
  await page.getByLabel(words.dictationDelivery).selectOption('shift-insert')
  await expect.poll(() => call(page, 'preferences')).toMatchObject({
    fields: { values: { dictation_delivery: 'shift-insert' } },
  })
  await page.getByLabel(words.dictationShortcut).fill('F9')
  await page.getByLabel(words.dictationHold).check()
  await page.locator('form').filter({ has: page.getByLabel(words.dictationShortcut) }).getByRole('button', { name: words.save }).click()
  await expect.poll(() => page.evaluate(() => window.testHarness.calls.filter((entry) => entry.name === 'preferences').at(-1)))
    .toMatchObject({ fields: { values: { dictation_hotkey: 'F9', dictation_hold: true } } })
  await page.getByText(words.dictationDictionary, { exact: true }).click()
  await page.getByLabel(words.dictationDictionary).fill('кодекс = Codex')
  await page.locator('form').filter({ has: page.getByLabel(words.dictationDictionary) }).getByRole('button', { name: words.save }).click()
  await expect.poll(() => page.evaluate(() => window.testHarness.calls.at(-1)))
    .toMatchObject({ fields: { values: { dictation_dictionary: 'кодекс = Codex' } } })
})

component('ModelCatalog', async (page) => {
  await button(page, words.modelCatalogLink).click()
  const url = 'https://models.example.test/studio-model.json'
  const input = page.getByLabel(words.modelCatalogURL)
  await input.fill(url)
  await input.press('Enter')
  await expect.poll(() => call(page, 'importModel')).toMatchObject({ fields: { url } })
  await expect(input).toBeHidden()
})

component('PcmProbe', async (page) => {
  await page.evaluate(() => window.testHarness.mockPcmMicrophone())
  await button(page, words.pcmStart).click()
  await expect(page.getByRole('status')).toHaveText(words.pcmListening)
  await button(page, words.pcmStop).click()
  await expect(page.getByRole('status')).toHaveText(words.pcmSample)
  await expect(button(page, words.listen)).toBeEnabled()
  expect(await call(page, 'pcmMicrophoneStopped')).toBeDefined()
  expect(await page.evaluate(() => window.testHarness.calls.filter(({ name }) => name === 'pcmProbe')
    .map(({ fields }) => fields?.start))).toEqual([true, false])
})

component('DictationWidget', async (page) => {
  const widget = page.getByRole('main')
  const text = page.getByRole('log', { name: words.dictation })
  await page.addStyleTag({ content: 'main[data-size="button"] { width: 86px; height: 76px; }' })
  await page.mouse.move(200, 100)
  await expect(widget).toHaveAttribute('data-size', 'button')
  await expect(button(page, words.close)).toBeHidden()
  await button(page, words.stopRecording).hover()
  await expect(button(page, words.close)).toBeVisible()
  await button(page, words.dictationExpand).click()
  await expect(widget).toHaveAttribute('data-size', 'medium')
  await expect(text).toHaveText('Live partial text')
  await expect(page.getByRole('status')).toHaveText(words.dictationPaused)
  await button(page, words.dictationExpand).click()
  await expect(widget).toHaveAttribute('data-size', 'large')
  await expect(button(page, words.stopRecording)).toBeEnabled()
  expect(await call(page, 'dictation.finish')).toBeUndefined()
  await button(page, words.stopRecording).click()
  await expect(text).toHaveText('Live partial text, including the last word.')
  await button(page, words.dictationCopy).click()
  expect(await call(page, 'dictation.copy')).toMatchObject({ fields: { value: 'Live partial text, including the last word.' } })
  await button(page, words.dictationEdit).click()
  const editor = page.getByRole('textbox', { name: words.dictationEdit })
  await expect(editor).toBeFocused()
  await editor.fill('Corrected note.')
  await button(page, words.dictationDone).click()
  await expect(text).toHaveText('Corrected note.')
  await button(page, words.dictation).click()
  await expect(text).toHaveText('Corrected note. Live partial text')
  await button(page, words.stopRecording).click()
  await expect(text).toHaveText('Corrected note. Live partial text, including the last word.')
  await button(page, words.dictationClear).click()
  await expect(text).toBeEmpty()
  await button(page, words.dictationCollapse).click()
  await expect(widget).toHaveAttribute('data-size', 'medium')
  await button(page, words.dictationCollapse).click()
  await expect(widget).toHaveAttribute('data-size', 'button')
})

component('Diagnostics', async (page) => {
  await button(page, words.showLogs).click()
  await expect(page.getByText(/app.started/)).toBeVisible()
  await page.getByRole('combobox', { name: words.diagnostics }).selectOption('error')
  await expect(page.getByText(/app.started/)).toBeHidden()
  await expect(page.getByText(/agent.failure/)).toBeVisible()
})

component('PeopleView', async (page) => {
  await button(page, words.addPerson).click()
  const create = page.getByRole('dialog', { name: words.addPerson })
  await create.getByLabel(words.personName).fill('Violetta')
  await create.getByRole('button', { name: words.addPerson }).click()
  await expect(page.getByRole('heading', { name: 'Violetta' })).toBeVisible()
  await expect(page.getByText(words.noPersonRecordings)).toBeVisible()
  await button(page, words.editPerson).click()
  const profile = page.getByRole('dialog', { name: words.editPerson })
  await profile.getByLabel(words.personName).fill('Violetta West')
  await profile.getByLabel(words.ownProfile).check()
  const email = profile.getByRole('textbox', { name: words.addEmail })
  await email.fill('v@example.test')
  await email.press('Enter')
  await email.fill('v.work@example.test')
  await profile.getByRole('button', { name: words.save }).click()
  await expect(profile).toBeHidden()
  await expect(page.getByRole('heading', { name: 'Violetta West' })).toBeVisible()
  await expect(page.getByText('v.work@example.test')).toBeVisible()
  await button(page, words.backToPeople).click()
  const search = page.getByRole('searchbox', { name: words.personSearch })
  await expect(search).toBeFocused()
  await search.fill('  WEST   v.work@example.test  ')
  await expect(button(page, 'Violetta West')).toBeVisible()
  await expect(page.getByText('v.work@example.test')).toBeVisible()
  await search.fill('missing')
  await expect(page.getByText(words.noPeopleMatches)).toBeVisible()
  await expect(button(page, 'Violetta West')).toHaveCount(0)
  await button(page, words.clearPeopleSearch).click()
  await expect(search).toBeEmpty()
  await expect(button(page, 'Violetta West')).toBeVisible()
})

component('PersonAvatar', async (page) => {
  await expect(page.getByText('МВ', { exact: true })).toBeVisible()
})

component('PersonCard', async (page) => {
  const card = button(page, 'Мария Волкова')
  await expect(card.getByText('maria@work.test', { exact: true })).toBeVisible()
  await expect(card.getByText('+1', { exact: true })).toBeVisible()
  await card.click()
  expect(await call(page, 'openProfile')).toBeDefined()
})

component('PeopleProfile', async (page) => {
  await expect(page.getByRole('heading', { name: 'Мария Волкова' })).toBeVisible()
  await expect(page.getByText('maria@work.test')).toBeVisible()
  await button(page, /^Launch recording/).click()
  expect(await call(page, 'openRecording')).toMatchObject({ fields: { value: job.id } })
  await page.getByText(words.voiceExamples + ' · 1', { exact: true }).click()
  await button(page, words.excludeVoiceExample).click()
  expect(await call(page, 'excludeVoiceExample')).toMatchObject({ fields: { value: job.id } })
})

component('PromptEditor', async (page) => {
  await expect(page.getByRole('heading', { name: 'First revision' })).toBeVisible()
  await button(page, words.downloadPrompt).click()
  expect(await call(page, 'downloadPrompt')).toEqual({ name: 'downloadPrompt', fields: { id: 'release' } })
  await button(page, 'Markdown').click()
  await page.getByRole('textbox', { name: words.promptText }).fill('## Edited revision')
  await button(page, words.save).click()
  expect(await call(page, 'saveSummaryPrompt')).toMatchObject({
    fields: { id: 'release', version: 1, body: '## Edited revision' },
  })
  await expect(page.getByRole('heading', { name: 'Edited revision' })).toBeVisible()
})

component('PromptWorkspace', async (page) => {
  await expect(page.getByRole('heading', { name: 'First revision' })).toBeVisible()
  await button(page, words.addPrompt).click()
  await expect(page.getByRole('textbox', { name: words.agentName })).toBeEmpty()
  await button(page, words.openPromptsFolder).click()
  expect(await call(page, 'openPromptDirectory')).toBeDefined()
})

component('AgentSettings', async (page) => {
  await expect(page.getByText('CLI · GPT-5.4 · High', { exact: true })).toBeVisible()
  await page.getByText('Codex', { exact: true }).locator('../../..').getByRole('button', { name: words.editAgent }).click()
  await expect(page.getByLabel(words.agentModel)).toHaveValue('GPT-5.4')
  await page.getByRole('combobox', { name: words.agentReasoning, exact: true }).selectOption({ label: words.reasoningLow })
  await button(page, words.save).click()
  expect(await call(page, 'saveSummaryAgent')).toMatchObject({ fields: { model: 'gpt-5.4', reasoning: 'low' } })
  await page.getByText('Devin CLI', { exact: true }).locator('../../..').getByRole('button', { name: words.editAgent }).click()
  await expect(page.getByText(words.harnessReasoning)).toBeVisible()
  await expect(page.getByRole('combobox', { name: words.agentReasoning, exact: true })).toHaveCount(0)
  await page.getByLabel(words.agentModel).fill('Claude Opus 4.6')
  await button(page, words.save).click()
  expect(await page.evaluate(() => window.testHarness.calls.filter(({ name }) => name === 'saveSummaryAgent').at(-1)))
    .toMatchObject({ fields: { adapter: 'devin', model: 'claude-opus-4.6', reasoning: '' } })
})

component('App', async (page) => {
  await button(page, words.library).click()
  await expect(page.getByRole('heading', { name: words.library })).toBeVisible()
  await expect(page.getByRole('button', { name: /Launch recording/ })).toBeVisible()
})

test('all renderer components have an explicit component test', async ({ page }) => {
  await page.goto('/tests/harness.html')
  expect(await page.evaluate(() => window.testHarness.files)).toEqual(covered.toSorted())
})
