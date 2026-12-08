import { expect, test, type Page } from '@playwright/test'
import { messages as words } from '../src/shared/i18n'
import { job, meeting, pendingJob } from './desktopFixture'
import type {} from './harness'

const covered: string[] = []
function component(name: string, assertion: (page: Page) => Promise<void>) {
  covered.push(name)
  test(name, async ({ page }) => {
    await page.goto('/tests/harness.html')
    await page.evaluate((name) => window.testHarness.render(name), name)
    await assertion(page)
  })
}
function button(page: Page, name: string | RegExp) { return page.getByRole('button', { name, exact: typeof name === 'string' }) }
function call(page: Page, name: string) {
  return page.evaluate((name) => window.testHarness.calls.find((entry) => entry.name === name), name)
}

component('Button', async (page) => {
  await button(page, 'Run').click()
  expect(await call(page, 'clicked')).toBeDefined()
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
  await expect(page.getByText('Weekly planning', { exact: true })).toHaveCount(0)
  await expect(page.locator('[data-theme=dark]')).toBeVisible()
})

component('MiniCalendar', async (page) => {
  await button(page, 'November 24, 2026').click()
  expect(await call(page, 'date')).toMatchObject({ fields: { value: 24 } })
})

component('MeetingDetails', async (page) => {
  await expect(page.getByText('Discuss the launch')).toBeVisible()
  await expect(page.getByText('Alex', { exact: true })).toBeVisible()
  await expect(page.getByText('Release', { exact: true })).toBeVisible()
  await button(page, words.joinGoogleMeet).click()
  expect(await call(page, 'openLink')).toMatchObject({ fields: { url: 'https://meet.google.com/abc-defg-hij' } })
  await button(page, words.goToLibraryRecording).click()
  expect(await call(page, 'openRecording')).toMatchObject({ fields: { value: { id: job.id } } })
})

component('RecordingActions', async (page) => {
  await button(page, words.rowActions).press('ArrowDown')
  await expect(page.getByRole('menuitem')).toHaveText([
    words.showLinkedMeeting, words.changeCalendarEvent, words.renameRecording, words.exportFiles, words.deleteTranscript,
  ])
  await page.getByRole('menuitem', { name: words.changeCalendarEvent }).click()
  expect(await call(page, 'editAssociation')).toBeDefined()
  await button(page, words.rowActions).click()
  await page.getByRole('menuitem', { name: words.exportFiles }).click()
  expect(await call(page, 'exportFiles')).toBeDefined()
})

component('RecordingMeta', async (page) => {
  await expect(page.getByText('1:02:05')).toBeVisible()
  await expect(page.getByText(/Release calendar/)).toBeVisible()
  await expect(page.getByText('/test/meeting-summary.md')).toBeVisible()
  await button(page, words.revealSummary).click()
  expect(await call(page, 'reveal')).toMatchObject({ fields: { value: 'summary' } })
  await button(page, meeting.title).click()
  expect(await call(page, 'meeting')).toMatchObject({ fields: { value: { id: meeting.id } } })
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
  await trigger.click()
  const search = page.getByRole('searchbox', { name: words.findTag })
  await expect(search).toBeFocused()
  await search.fill('rele')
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
  await button(page, words.markdownSource).click()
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
  await expect(page.getByText(words.devinReasoning)).toBeVisible()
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
