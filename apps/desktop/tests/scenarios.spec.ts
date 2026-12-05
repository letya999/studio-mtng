import { expect, test } from '@playwright/test'
import { messages as words } from '../src/shared/i18n'
import { finished, job, meeting, pendingJob } from './desktopFixture'
import type {} from './harness'

test.beforeEach(async ({ page }) => {
  await page.goto('/tests/harness.html')
  await page.evaluate(() => window.testHarness.render('App'))
})

test('workspace screens keep recording and the same overflow menu in the header', async ({ page }) => {
  const header = page.getByRole('banner')
  const navigation = page.getByRole('navigation', { name: words.workspace })
  const screens = [words.calendar, words.inbox, words.library, words.people, words.models,
    words.prompts, words.aiAgents, words.settings]
  for (const screen of screens) {
    const destination = navigation.getByRole('button', { name: screen })
    await destination.click()
    if (screen === words.settings) {
      await expect(page.getByRole('navigation', { name: words.settings })).toBeVisible()
    } else {
      await expect(destination).toHaveAttribute('aria-current', 'page')
    }
    await expect(header.getByRole('button', { name: words.startRecording, exact: true })).toBeVisible()
    await expect(header.getByRole('button', { name: words.importMedia, exact: true })).toHaveCount(0)
    await expect(header.getByRole('button', { name: words.openDictation, exact: true })).toHaveCount(0)
    await header.getByRole('button', { name: words.workspaceActions }).click()
    const menu = header.getByRole('menu', { name: words.workspaceActions })
    await expect(menu.getByRole('menuitem')).toHaveText([words.importMedia, words.startDictation, words.refreshCalendar])
    if (screen === words.settings) {
      await menu.getByRole('menuitem', { name: words.refreshCalendar }).click()
      await expect.poll(() => page.evaluate(() => window.testHarness.calls.some(({ name }) => name === 'sync'))).toBe(true)
    } else {
      await page.keyboard.press('Escape')
    }
    await expect(menu).toBeHidden()
  }
})

test('calendar groups actual overlaps and retains meeting details across presentation changes', async ({ page }) => {
  await page.goto('/tests/harness.html')
  await page.evaluate(({ original, summary }) => {
    const day = new Date().toISOString().slice(0, 10)
    const at = (clock: string) => day + 'T' + clock + ':00Z'
    const { snapshot } = window.testHarness
    snapshot.events = [
      { ...original, start: at('11:00'), end: at('12:00'),
        meeting_url: 'https://telemost.yandex.ru/j/123456789', attendees: ['Alex', 'Dana', 'Pat', 'Fourth attendee'] },
      { ...original, id: 'parallel', title: 'Parallel meeting', start: at('11:30'), end: at('12:30') },
      { ...original, id: 'adjacent', title: 'Later, separate meeting', start: at('12:30'), end: at('13:00') },
    ]
    snapshot.jobs = snapshot.jobs.filter((recording) => recording.event_key === original.id)
    snapshot.summaries = { [summary.id]: summary }
    return window.testHarness.render('App')
  }, { original: meeting, summary: finished })
  await expect(page.getByText(words.allDay, { exact: true })).toHaveCount(0)
  await expect(page.getByText('Later, separate meeting', { exact: true })).toBeVisible()
  await page.getByText('2 ' + words.meetingCountMany, { exact: true }).click()
  const overlaps = page.getByRole('region', { name: words.overlappingMeetings })
  await expect(overlaps.getByRole('button', { name: /Parallel meeting/ })).toBeVisible()
  await expect(overlaps.getByText('11:30–12:00', { exact: true })).toBeVisible()
  await overlaps.getByRole('button', { name: /Launch planning/ }).click()
  const dialog = page.getByRole('dialog', { name: meeting.title })
  await dialog.getByRole('button', { name: words.joinTelemost }).click()
  expect(await page.evaluate(() => window.testHarness.calls.find((call) => call.name === 'openLink')))
    .toMatchObject({ fields: { url: 'https://telemost.yandex.ru/j/123456789' } })
  await dialog.getByRole('button', { name: words.showAllAttendees }).click()
  await dialog.getByRole('button', { name: words.meetingInPanel }).click()
  const panel = page.getByRole('complementary', { name: meeting.title })
  await expect(panel.getByText('Fourth attendee')).toBeVisible()
  await panel.getByRole('button', { name: words.meetingInDialog }).click()
  await expect(dialog.getByText('Fourth attendee')).toBeVisible()
  await expect(dialog.getByRole('button', { name: words.addMeetingMaterial })).toBeHidden()
  await dialog.getByRole('button', { name: words.summaryTask }).click()
  await expect(page.getByRole('tabpanel', { name: words.summaryTask })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Launch decisions' })).toBeVisible()
  await page.getByRole('button', { name: words.calendar, exact: true }).click()
  await page.getByText('2 ' + words.meetingCountMany, { exact: true }).click()
  await overlaps.getByRole('button', { name: /Launch planning/ }).click()
  await dialog.getByRole('button', { name: new RegExp('^' + words.transcript) }).click()
  await expect(page.getByText('Ship on Tuesday.', { exact: true })).toBeVisible()
  await expect(page.getByRole('tabpanel', { name: words.transcript, exact: true })).toBeFocused()
})

test('empty meeting exposes only applicable actions and keeps its calendar provider separate', async ({ page }) => {
  await page.goto('/tests/harness.html')
  await page.evaluate((original) => {
    const { snapshot } = window.testHarness
    const day = original.start.slice(0, 10)
    const nextDay = new Date(Date.parse(day) + 86_400_000).toISOString().slice(0, 10)
    snapshot.events = [
      { ...original, attendees: [], description: '', url: 'https://outlook.office.com/calendar/item/example',
        meeting_url: 'https://teams.microsoft.com/l/meetup-join/example' },
      { ...original, id: 'all-day', title: 'All-day release', all_day: true, start_date: day, end_date: nextDay },
    ]
    snapshot.jobs = []
    return window.testHarness.render('App')
  }, meeting)
  await expect(page.getByText('All-day release', { exact: true })).toBeVisible()
  await page.getByText(meeting.title, { exact: true }).click()
  const dialog = page.getByRole('dialog', { name: meeting.title })
  await expect(dialog.getByRole('heading', { name: words.attendees })).toHaveCount(0)
  await expect(dialog.getByRole('heading', { name: words.description })).toHaveCount(0)
  await expect(dialog.getByRole('button', { name: words.joinTeams })).toBeVisible()
  await expect(dialog.getByText(/· Outlook$/)).toBeVisible()
  await dialog.getByRole('button', { name: words.meetingActions }).click()
  await page.getByRole('menuitem', { name: words.openOutlookEvent }).click()
  expect(await page.evaluate(() => window.testHarness.calls.find((call) => call.name === 'openLink')))
    .toMatchObject({ fields: { url: 'https://outlook.office.com/calendar/item/example' } })
  await dialog.getByRole('button', { name: words.addMeetingMaterial }).click()
  await expect(page.getByRole('menuitem', { name: words.attachTranscriptFile })).toBeVisible()
})

test('leaving Recording settings stops the PCM microphone test', async ({ page }) => {
  await page.evaluate(() => window.testHarness.mockPcmMicrophone())
  await page.getByRole('button', { name: words.settings, exact: true }).click()
  await page.getByRole('button', { name: words.recordingMode, exact: true }).click()
  await page.getByRole('button', { name: words.pcmStart }).click()
  await expect(page.getByText(words.pcmListening)).toBeVisible()
  await page.getByRole('button', { name: words.appearance, exact: true }).click()
  await expect(page.getByRole('heading', { name: words.pcmProbe })).toBeHidden()
  await expect.poll(() => page.evaluate(() => window.testHarness.calls.some(({ name, fields }) =>
    name === 'pcmProbe' && fields?.start === false))).toBe(true)
  expect(await page.evaluate(() => window.testHarness.calls.some(({ name }) => name === 'pcmMicrophoneStopped'))).toBe(true)
  await page.getByRole('button', { name: words.recordingMode, exact: true }).click()
  await expect(page.getByRole('button', { name: words.listen, exact: true })).toBeHidden()
})

test('cold start captures speech before the model is ready and stop sends the tail only to the draft', async ({ page }) => {
  await page.goto('/tests/harness.html')
  await page.evaluate(() => {
    window.testHarness.holdDictationModel()
    return window.testHarness.render('DictationWidget')
  })
  await expect(page.getByRole('status')).toHaveText(words.dictationMicWarming)
  await expect(page.getByRole('main')).toHaveAttribute('data-size', 'medium')
  expect(await page.evaluate(() => window.testHarness.calls.some((row) => row.name === 'dictation.audio'))).toBe(false)
  const stop = page.getByRole('button', { name: words.stopRecording, exact: true })
  await stop.click()
  await expect.poll(() => page.evaluate(() => window.testHarness.calls.some((row) => row.name === 'pcmMicrophoneStopped'))).toBe(true)
  await page.evaluate(() => window.testHarness.releaseDictationModel())
  await expect(page.getByRole('log')).toHaveText('Live partial text, including the last word.')
  const commands = await page.evaluate(() => window.testHarness.calls
    .filter((row) => ['dictation.stopDelivery', 'dictation.audio', 'dictation.finish'].includes(row.name)))
  expect(commands[0]?.name).toBe('dictation.stopDelivery')
  expect(commands.at(-1)?.name).toBe('dictation.finish')
  expect(commands.find((row) => row.name === 'dictation.audio')?.fields).toMatchObject({ audible: true })
})

test('an unplugged microphone stops delivery and the widget can retry with the system input', async ({ page }) => {
  await page.goto('/tests/harness.html')
  await page.evaluate(() => {
    window.testHarness.snapshot.settings.audio_input = 'mic-usb'
    return window.testHarness.render('DictationWidget')
  })
  await expect.poll(() => page.evaluate(() => window.testHarness.calls.some((row) => row.name === 'dictation.audio'))).toBe(true)
  await page.evaluate(() => window.testHarness.disconnectMic())
  await expect(page.getByRole('alert')).toHaveText(words.pcmInterrupted)
  await page.getByRole('button', { name: words.dictationUseWindowsMic }).click()
  await expect.poll(() => page.evaluate(() => window.testHarness.calls.filter((row) => row.name === 'pcmMicrophoneOpened')
    .map((row) => row.fields?.audio))).toEqual([
      { channelCount: 1, deviceId: { exact: 'mic-usb' } }, { channelCount: 1 },
    ])
})

test('dragging the floating microphone leaves dictation running and the controls visible', async ({ page }) => {
  await page.goto('/tests/harness.html')
  await page.evaluate(() => window.testHarness.render('DictationWidget'))
  const widget = page.getByRole('main')
  const stop = page.getByRole('button', { name: words.stopRecording, exact: true })
  const expand = page.getByRole('button', { name: words.dictationExpand })
  await stop.hover()
  const bounds = (await stop.boundingBox())!
  await page.mouse.down()
  await page.mouse.move(bounds.x + bounds.width / 2 + 10, bounds.y + bounds.height / 2)
  await expect(widget).toHaveClass(/dragging/)
  await expect(expand).toBeVisible()
  await page.mouse.up()
  await expect(widget).not.toHaveClass(/dragging/)
  await expect(stop).toHaveAttribute('aria-pressed', 'true')

  await expand.click()
  const grip = page.getByTitle(words.dictationDrag)
  await grip.hover()
  const header = (await grip.boundingBox())!
  await page.mouse.down()
  await page.mouse.move(header.x + header.width / 2 + 10, header.y + header.height / 2)
  await expect(widget).toHaveClass(/dragging/)
  await page.mouse.up()
  await stop.click()
  await expect(page.getByRole('button', { name: words.dictation, exact: true })).toBeVisible()
  expect(await page.evaluate(() => window.testHarness.calls.flatMap(({ name, fields }) =>
    name === 'dictation.drag' ? [fields?.value] : name === 'dictation.stopDelivery' ? [name] : [],
  ))).toEqual(['start', 'stop', 'start', 'stop', 'dictation.stopDelivery'])
})

test('continue here closes the old dictation and appends the new session to the draft', async ({ page }) => {
  await page.goto('/tests/harness.html')
  await page.evaluate(() => window.testHarness.render('DictationWidget'))
  await page.getByRole('button', { name: words.stopRecording, exact: true }).hover()
  await page.getByRole('button', { name: words.dictationExpand }).click()
  const draft = page.getByRole('log', { name: words.dictation })
  const move = page.getByRole('button', { name: words.dictationContinueHere })
  await move.click()
  await expect(draft).toHaveText('Live partial text, including the last word. Live partial text')
  expect(await page.evaluate(() => window.testHarness.calls.map(({ name }) => name)
    .filter((name) => name === 'dictation.start' || name === 'dictation.finish')))
    .toEqual(['dictation.start', 'dictation.finish', 'dictation.start'])
})

test('closing the dictation widget cancels in-flight audio before hiding', async ({ page }) => {
  await page.goto('/tests/harness.html')
  await page.evaluate(() => window.testHarness.render('DictationWidget'))
  await page.getByRole('button', { name: words.stopRecording, exact: true }).hover()
  await page.getByRole('button', { name: words.dictationExpand }).click()
  const draft = page.getByRole('log', { name: words.dictation })
  await expect(draft).toHaveText('Live partial text')
  await page.evaluate(() => window.testHarness.holdDictationAudio())
  await expect.poll(() => page.evaluate(() => window.testHarness.calls.some(
    ({ name, fields }) => name === 'dictation.audio' && fields?.held === true,
  ))).toBe(true)
  await page.getByRole('button', { name: words.close, exact: true }).click()
  await expect(page.getByRole('main')).toHaveAttribute('data-size', 'button')
  await page.evaluate(() => window.testHarness.releaseDictationAudio())
  expect(await page.evaluate(() => window.testHarness.calls.map(({ name }) => name)
    .filter((name) => ['dictation.cancel', 'dictation.finish', 'dictation.close'].includes(name))))
    .toEqual(['dictation.cancel', 'dictation.close'])
})

test('stop returns to idle while a decoder packet is still blocked', async ({ page }) => {
  await page.goto('/tests/harness.html')
  await page.evaluate(() => window.testHarness.render('DictationWidget'))
  await page.getByRole('button', { name: words.stopRecording, exact: true }).hover()
  await page.getByRole('button', { name: words.dictationExpand }).click()
  await expect(page.getByRole('log', { name: words.dictation })).toHaveText('Live partial text')
  await page.evaluate(() => window.testHarness.holdDictationAudio())
  await expect.poll(() => page.evaluate(() => window.testHarness.calls.some(
    ({ name, fields }) => name === 'dictation.audio' && fields?.held === true,
  ))).toBe(true)
  await page.getByRole('button', { name: words.stopRecording, exact: true }).click()
  await expect(page.getByRole('button', { name: words.dictation, exact: true })).toBeEnabled({ timeout: 3000 })
  await expect(page.getByRole('log', { name: words.dictation })).toHaveText('Live partial text')
  expect(await page.evaluate(() => window.testHarness.calls.some(
    ({ name, fields }) => name === 'dictation.problem' && fields?.value === 'finishTimeout',
  ))).toBe(true)
  await page.evaluate(() => window.testHarness.releaseDictationAudio())
})

test('choose and download dictation models from the catalog without changing the meeting model', async ({ page }) => {
  await page.evaluate(() => {
    const { snapshot } = window.testHarness
    const voice = { ...snapshot.models[0], label: 'Voice one', id: 'voice-one', role: 'dictation' }
    snapshot.settings.dictation_model = voice.id
    snapshot.models.push(voice, { ...voice, label: 'Voice two', id: 'voice-two' },
      { ...voice, label: 'Voice three', id: 'voice-three', ready: false })
  })
  await page.getByRole('button', { name: words.models, exact: true }).click()
  await expect(page.getByRole('heading', { name: words.dictationModels })).toBeVisible()
  const row = (label: string) => page.locator('.model-row').filter({ has: page.getByRole('heading', { name: label }) })
  await expect(row('Voice one').getByRole('radio')).toBeChecked()
  await row('Voice two').getByRole('radio').check()
  await expect.poll(() => page.evaluate(() => window.testHarness.calls.find((entry) => entry.name === 'preferences')?.fields))
    .toEqual({ values: { dictation_model: 'voice-two' } })
  await expect(row('Voice three').getByRole('radio')).toBeDisabled()
  await row('Voice three').getByRole('button', { name: words.download }).click()
  expect(await page.evaluate(() => window.testHarness.calls.find((entry) => entry.name === 'preload')?.fields))
    .toEqual({ id: 'voice-three' })
})

test('send a recording to an agent and read the resulting Markdown table', async ({ page }) => {
  await page.getByRole('button', { name: words.library, exact: true }).click()
  await page.getByRole('button', { name: /Launch recording/ }).click()
  await page.locator('.heading').getByRole('button', { name: words.rowActions }).click()
  await page.getByRole('menuitem', { name: words.sendSummary }).click()
  await page.getByLabel(words.summaryComment).fill('Show owners')
  await page.getByRole('button', { name: words.summarySend }).click()
  await expect(page.getByRole('dialog')).toBeHidden()
  await page.getByRole('tab', { name: words.summaryTask, exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Launch decisions' })).toBeVisible()
  await expect(page.getByRole('row', { name: 'Ship on Tuesday Alex' })).toBeVisible()
})

test('edit a prompt in source, preview its table and restore a saved revision', async ({ page }) => {
  await page.getByRole('button', { name: words.prompts, exact: true }).click()
  await expect(page.getByRole('heading', { name: 'First revision' })).toBeVisible()
  await page.getByRole('button', { name: words.markdownSource, exact: true }).click()
  await page.getByRole('textbox', { name: words.promptText }).fill('| Current |\n| --- |\n| Plan |')
  await page.getByRole('button', { name: words.markdownPreview, exact: true }).click()
  await expect(page.getByRole('cell', { name: 'Plan' })).toBeVisible()
  await page.getByRole('button', { name: words.save, exact: true }).click()
  await expect(page.getByText(/Version 2/)).toBeVisible()
  await page.getByRole('button', { name: words.promptHistory }).click()
  await page.getByRole('combobox', { name: words.promptHistory }).selectOption('1')
  await page.getByRole('button', { name: words.restorePrompt }).click()
  await expect(page.getByRole('heading', { name: 'First revision' })).toBeVisible()
  await expect(page.getByText(/Version 3/)).toBeVisible()
})

test('link an inbox recording to a meeting and queue it for transcription', async ({ page }) => {
  await page.evaluate((id) => {
    window.testHarness.snapshot.jobs = window.testHarness.snapshot.jobs.map((item) =>
      item.id === id ? { ...item, state: 'failed', error: 'Transcription failed' } : item)
  }, pendingJob.id)
  await page.getByRole('button', { name: new RegExp('^' + words.inbox) }).click()
  await page.getByRole('button', { name: /Pending recording/ }).click()
  await page.locator('.job-heading').getByRole('button', { name: words.rowActions }).click()
  await page.getByRole('menuitem', { name: words.retry }).click()
  await page.getByLabel(words.pickEvent).selectOption(meeting.id)
  await page.getByRole('button', { name: words.transcribe, exact: true }).click()
  await expect(page.getByRole('dialog')).toBeHidden()
  await expect(page.getByRole('button', { name: /Launch planning.*Queued/ })).toBeVisible()
})

test('submit several recordings as one batch and keep a file error isolated', async ({ page }) => {
  await page.evaluate(() => window.testHarness.mediaSelection.paths.push('/week/one.wav', '/week/broken.wav', '/week/two.wav'))
  await page.getByRole('button', { name: words.workspaceActions }).click()
  await page.getByRole('menuitem', { name: words.importMedia }).click()
  await expect(page.getByRole('dialog')).toBeVisible()
  await expect(page.getByText('one.wav')).toBeVisible()
  await expect(page.getByText('two.wav')).toBeVisible()
  await page.getByRole('button', { name: words.transcribe, exact: true }).click()
  await expect(page.getByRole('dialog')).toBeHidden()
  const batch = await page.evaluate(() => window.testHarness.calls.find((call) => call.name === 'submitTranscriptionBatch'))
  expect(batch?.fields?.paths).toEqual(['/week/one.wav', '/week/broken.wav', '/week/two.wav'])
  await expect(page.getByRole('button', { name: /one\.wav/ })).toBeVisible()
  await expect(page.getByRole('button', { name: /two\.wav/ })).toBeVisible()
})

test('move a transcript Markdown file into a folder chosen in Explorer', async ({ page }) => {
  await page.evaluate(() => { window.studio!.choose = async () => '/target/transcripts' })
  await page.getByRole('button', { name: words.library, exact: true }).click()
  await page.getByRole('button', { name: /Launch recording/ }).click()
  await page.locator('.heading').getByRole('button', { name: words.rowActions }).click()
  await page.getByRole('menuitem', { name: words.exportFiles }).click()
  await page.locator('[data-export-kind=transcript]').getByRole('button', { name: words.moveToFolder }).click()
  await expect.poll(async () => page.evaluate(() => window.testHarness.calls.find((call) => call.name === 'export')?.fields))
    .toMatchObject({ id: 'a'.repeat(32), destination: 'local-transcript', remove_video: false })
  expect(await page.evaluate(() => window.testHarness.calls.find((call) => call.name === 'localFolder')?.fields))
    .toEqual({ path: '/target/transcripts', kind: 'transcript' })
})

test('open the export dialog from library row actions', async ({ page }) => {
  await page.getByRole('button', { name: words.library, exact: true }).click()
  const row = page.locator('.record-entry').filter({ hasText: 'Launch recording' })
  await row.getByRole('button', { name: words.rowActions }).click()
  await page.getByRole('menuitem', { name: words.exportFiles }).click()
  await expect(page.getByRole('dialog', { name: words.exportFiles })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Launch recording' })).toBeVisible()
})

test('rename a recording from the library actions', async ({ page }) => {
  await page.getByRole('button', { name: words.library, exact: true }).click()
  const row = page.locator('.record-entry').filter({ hasText: 'Launch recording' })
  await row.getByRole('button', { name: words.rowActions }).click()
  await page.getByRole('menuitem', { name: words.renameRecording }).click()
  await page.getByRole('dialog').getByLabel(words.title).fill('Launch decision record')
  await page.getByRole('dialog').getByRole('button', { name: words.save, exact: true }).click()
  await expect(page.getByRole('dialog')).toBeHidden()
  await expect(page.getByRole('button', { name: /Launch decision record/ })).toBeVisible()
  expect(await page.evaluate(() => window.testHarness.calls.find((call) => call.name === 'linkMeeting')?.fields))
    .toMatchObject({ id: job.id, metadata: { title: 'Launch decision record' } })
})

test('rename a failed task without requeueing it', async ({ page }) => {
  await page.evaluate((id) => {
    window.testHarness.snapshot.jobs = window.testHarness.snapshot.jobs.map((item) =>
      item.id === id ? { ...item, state: 'failed', error: 'Transcription failed' } : item)
  }, pendingJob.id)
  await page.getByRole('button', { name: new RegExp('^' + words.inbox) }).click()
  const row = page.locator('.record-entry').filter({ hasText: 'Pending recording' })
  await row.getByRole('button', { name: words.rowActions }).click()
  await page.getByRole('menuitem', { name: words.renameRecording }).click()
  await page.getByRole('dialog').getByLabel(words.title).fill('Recovered interview')
  await page.getByRole('dialog').getByRole('button', { name: words.save, exact: true }).click()
  await expect(page.getByRole('button', { name: /Recovered interview/ })).toBeVisible()
  expect(await page.evaluate(() => window.testHarness.calls.find((call) => call.name === 'queue'))).toBeUndefined()
})

test('name a voice, link a calendar email, and reopen the transcript from People', async ({ page }) => {
  await page.getByRole('button', { name: words.library, exact: true }).click()
  await page.getByRole('button', { name: /Launch recording/ }).click()
  const article = page.locator('article.transcript')
  await article.getByRole('button', { name: words.linkParticipant }).click()
  const link = article.getByRole('dialog', { name: words.linkParticipant })
  await expect(link).toContainText('alex@example.test')
  await link.getByRole('button', { name: words.addPerson }).click()
  await link.getByLabel(words.personName).fill('Alexandra')
  await link.getByRole('button', { name: words.save }).click()
  await expect(article.getByRole('button', { name: 'Alexandra' })).toBeVisible()
  await article.locator('.heading').getByRole('button', { name: words.rowActions }).click()
  await page.getByRole('menuitem', { name: words.review }).click()
  await article.getByRole('heading', { name: /Speaker 1/ }).getByRole('button').click()
  await article.getByRole('button', { name: new RegExp(words.assignGroup) }).click()
  const assign = article.getByRole('dialog', { name: new RegExp(words.assignGroup) })
  await assign.getByRole('searchbox').fill('alex@example.test')
  await assign.getByRole('button', { name: /Alexandra/ }).click()
  await expect(article.getByRole('heading', { name: /Alexandra/ })).toBeVisible()
  await page.getByRole('button', { name: words.people, exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Alexandra' })).toBeVisible()
  await expect(page.getByText('alex@example.test')).toBeVisible()
  await page.getByRole('region', { name: 'Alexandra' }).getByRole('button', { name: job.title }).click()
  await article.getByRole('tab', { name: words.transcript, exact: true }).click()
  await article.getByRole('button', { name: words.transcriptBySpeaker }).click()
  await expect(article.locator('.segment').getByRole('button', { name: 'Alexandra' })).toBeVisible()
  await article.getByRole('button', { name: words.diarizationOptions }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByLabel(words.speakerCount).fill('2')
  await dialog.getByRole('button', { name: words.rediarizeWithCount }).click()
  await expect(dialog).toBeHidden()
  expect(await page.evaluate(() => window.testHarness.calls.find((call) => call.name === 'rediarize')?.fields))
    .toMatchObject({ id: job.id, speaker_count: 2 })
})

test('delete a failed transcription task after confirmation', async ({ page }) => {
  await page.evaluate(() => {
    window.testHarness.snapshot.jobs = window.testHarness.snapshot.jobs.map((item) => item.state === 'inbox'
      ? { ...item, state: 'failed', error: 'Transcription failed' }
      : item)
  })
  await page.getByRole('button', { name: new RegExp('^' + words.inbox) }).click()
  const row = page.locator('.record-entry').filter({ hasText: 'Pending recording' })
  await expect(row).toContainText('Transcription failed', { timeout: 3000 })
  await row.getByRole('button', { name: words.rowActions }).click()
  await page.getByRole('menuitem', { name: words.deleteTask }).click()
  await expect(page.getByRole('dialog')).toContainText(words.deleteTranscriptionTaskDetail)
  await page.getByRole('dialog').getByRole('button', { name: words.deleteTask }).click()
  await expect.poll(async () => page.evaluate(() => window.testHarness.calls.find((call) => call.name === 'deleteTask')?.fields?.id)).toBe('b'.repeat(32) + ':transcription')
  await expect(page.getByRole('dialog')).toBeHidden()
  await expect(row).toBeHidden()
})

test('show only queued, running and failed tasks', async ({ page }) => {
  await page.evaluate(({ job, pendingJob }) => {
    window.testHarness.snapshot.tasks = [
      { id: job.id + ':transcription', job_id: job.id, kind: 'transcription', title: 'Completed recording', started: job.started, event_key: null, state: 'ready', stage: null, progress: 1, error: null, result: job.result, result_available: true, action: '' },
      { id: pendingJob.id + ':transcription', job_id: pendingJob.id, kind: 'transcription', title: pendingJob.title, started: pendingJob.started, event_key: null, state: 'running', stage: 'transcribe', progress: 0.4, error: null, result: null, result_available: false, action: 'cancel' },
      { id: job.id + ':summary', job_id: job.id, kind: 'summary', title: job.title, started: job.started, event_key: null, state: 'failed', stage: 'summary', progress: 0, error: 'Agent failed', result: null, result_available: false, action: 'retry_summary' },
    ]
  }, { job, pendingJob })
  await page.getByRole('button', { name: new RegExp('^' + words.inbox) }).click()
  await expect(page.getByText('Pending recording')).toBeVisible()
  await expect(page.getByText('Agent failed')).toBeVisible()
  await expect(page.getByText('Completed recording')).toHaveCount(0)
})

test('open the linked recording from a calendar meeting', async ({ page }) => {
  await page.getByText(meeting.title, { exact: true }).click()
  await page.getByRole('button', { name: words.goToLibraryRecording }).click()
  await expect(page.getByRole('heading', { name: 'Launch recording' })).toBeVisible()
  await expect(page.getByRole('tabpanel', { name: words.meetingDetailsTab }).getByText('Discuss the launch')).toBeVisible()
  await page.getByRole('tab', { name: words.transcript, exact: true }).click()
  await expect(page.getByText('Ship on Tuesday.')).toBeVisible()
})

test('edit a searched transcript chunk and keep local files separate from Drive copies', async ({ page }) => {
  const drive = 'https://drive.google.com/file/d/fixture-copy'
  await page.evaluate(({ id, ready, url }) => {
    const { snapshot, transcript } = window.testHarness
    snapshot.recording_tags = { [id]: ['Release'] }
    snapshot.summaries = { [id]: ready }
    transcript.segments.push({
      speaker: 'SPEAKER_01', start: 30, end: 39, timecode: '00:30 – 00:39', text: 'Review the schedule.',
    })
    transcript.exports = [{ kind: 'transcript', destination: 'drive-demo', url, name: 'launch.md' }]
    transcript.audio = true
    let paused = true
    let position = 0
    Object.defineProperties(HTMLMediaElement.prototype, {
      paused: { configurable: true, get: () => paused },
      duration: { configurable: true, get: () => 90 },
      currentTime: { configurable: true, get: () => position, set: (value: number) => { position = value } },
      play: { configurable: true, value(this: HTMLMediaElement) {
        paused = false
        this.dispatchEvent(new Event('play'))
        return Promise.resolve()
      } },
      pause: { configurable: true, value(this: HTMLMediaElement) {
        paused = true
        this.dispatchEvent(new Event('pause'))
      } },
    })
  }, { id: job.id, ready: finished, url: drive })
  await page.getByRole('button', { name: words.library, exact: true }).click()
  await page.getByRole('button', { name: /Launch recording/ }).click()
  const article = page.locator('article.transcript')
  await article.getByRole('button', { name: 'Release', exact: true }).click()
  await article.getByRole('button', { name: words.tagSage }).click()
  await expect(page.locator('.items').getByText('Release', { exact: true })).toHaveAttribute('data-color', 'sage')
  await article.getByRole('tab', { name: words.transcript, exact: true }).click()
  const search = article.getByRole('searchbox', { name: words.findTranscript })
  await search.fill('schedule')
  await expect(article.getByText('Ship on Tuesday.')).toBeHidden()
  await article.getByRole('button', { name: words.editTranscriptText }).click()
  await article.getByRole('textbox', { name: words.editTranscriptText }).fill('Approve the budget.')
  await article.getByRole('button', { name: words.save, exact: true }).click()
  await expect(article.getByText(words.noTranscriptMatches)).toBeVisible()
  await search.clear()
  const rows = article.locator('.segment')
  await expect(rows.nth(1).getByText('Approve the budget.')).toBeVisible()
  await article.getByRole('button', { name: words.transcriptBySpeaker }).click()
  await rows.nth(1).getByRole('button', { name: 'Speaker 2' }).click()
  await article.getByRole('dialog', { name: new RegExp(words.onlyThisChunk) }).getByRole('button', { name: 'Speaker 1' }).click()
  await expect(rows.nth(1).getByRole('button', { name: 'Speaker 1' })).toBeVisible()
  await expect(rows.nth(0).getByText('Ship on Tuesday.')).toBeVisible()
  await rows.nth(1).getByRole('button', { name: words.playChunk + ' · 00:30' }).click()
  const audio = article.locator('audio')
  await expect(audio).toHaveJSProperty('currentTime', 30)
  await expect(audio).toHaveJSProperty('paused', false)
  await audio.evaluate((player: HTMLAudioElement) => {
    player.currentTime = 40
    player.dispatchEvent(new Event('timeupdate'))
  })
  await expect(audio).toHaveJSProperty('paused', true)
  await expect(audio).toHaveJSProperty('currentTime', 39)
  await article.getByRole('button', { name: words.download, exact: true }).click()
  await article.getByRole('tab', { name: words.summaryTask }).click()
  await expect(article.getByRole('cell', { name: 'Ship on Tuesday' })).toBeVisible()
  await article.getByRole('button', { name: words.download, exact: true }).click()
  await article.getByRole('tab', { name: words.libraryFiles }).click()
  const disk = article.getByRole('region', { name: words.onThisComputer })
  const cloud = article.getByRole('region', { name: words.drive })
  await expect(disk.getByText('/test/launch.md')).toBeVisible()
  await expect(cloud.getByText('/test/launch.md')).toHaveCount(0)
  await cloud.getByRole('button', { name: words.openInDrive }).click()
  expect(await page.evaluate(() => window.testHarness.calls.filter(({ name }) => name === 'downloadRecordingDocument').map(({ fields }) => fields)))
    .toEqual([{ id: job.id, kind: 'result' }, { id: job.id, kind: 'summary' }])
  expect(await page.evaluate(() => window.testHarness.calls.find(({ name }) => name === 'openLink')?.fields?.url)).toBe(drive)
})

test('search library recordings by tags', async ({ page }) => {
  await page.evaluate((id) => { window.testHarness.snapshot.recording_tags = { [id]: ['Release'] } }, job.id)
  await page.getByRole('button', { name: words.library, exact: true }).click()
  await page.getByLabel(words.searchRecordingTags).fill('Release')
  await expect(page.getByRole('button', { name: /Launch recording/ })).toBeVisible()
  await page.getByLabel(words.searchRecordingTags).fill('Missing')
  await expect(page.getByText(words.noRecordingTagMatches)).toBeVisible()
})


test('edit recording tags and rename a tag across recordings', async ({ page }) => {
  await page.evaluate(({ first, second }) => {
    window.testHarness.snapshot.recording_tags = { [first]: ['Release'], [second]: ['Release', 'Ops'] }
  }, { first: job.id, second: pendingJob.id })
  await page.getByRole('button', { name: words.library, exact: true }).click()
  await page.getByRole('button', { name: /Launch recording/ }).click()
  const editor = page.locator('.recording-tags')
  await editor.getByRole('button', { name: words.editRecordingTags }).click()
  await editor.getByLabel(words.recordingTags).fill('Release, Offline')
  await editor.getByRole('button', { name: words.save }).click()
  await expect(editor.getByText('Offline')).toBeVisible()
  await expect.poll(async () => page.evaluate(() => window.testHarness.calls.find((call) => call.name === 'setRecordingTags')?.fields?.tags)).toEqual(['Release', 'Offline'])

  await editor.getByRole('button', { name: words.editRecordingTags }).click()
  await editor.getByLabel(words.renameTagEverywhere).selectOption('Release')
  await editor.getByLabel(words.newTagName).fill('Launch')
  await editor.getByRole('button', { name: words.renameTag }).click()
  await expect(editor.getByRole('button', { name: 'Launch', exact: true })).toBeVisible()
  await expect.poll(async () => page.evaluate(() => window.testHarness.calls.find((call) => call.name === 'renameRecordingTag')?.fields)).toEqual({ old: 'Release', new: 'Launch' })
  await expect.poll(async () => page.evaluate((id) => window.testHarness.snapshot.recording_tags?.[id], pendingJob.id)).toEqual(['Launch', 'Ops'])
})

test('use the same recording actions in the library row and transcript heading', async ({ page }) => {
  await page.getByRole('button', { name: words.library, exact: true }).click()
  const row = page.locator('.record-entry').filter({ hasText: 'Launch recording' })
  await row.getByRole('button', { name: words.rowActions }).click()
  const rowActions = await page.getByRole('menuitem').allTextContents()
  await page.keyboard.press('Escape')
  await row.getByRole('button', { name: /Launch recording/ }).click()
  await page.locator('.heading').getByRole('button', { name: words.rowActions }).click()
  const detailActions = await page.getByRole('menuitem').allTextContents()
  expect(detailActions).toEqual(rowActions)
})

test('show diarization models in a separate models group', async ({ page }) => {
  await page.evaluate(() => {
    window.testHarness.snapshot.models = [
      ...window.testHarness.snapshot.models,
      { id: 'sherpa-onnx-pyannote-segmentation-3-0', role: 'segmentation', path: '/models/seg', bytes: 5_000_000, ready: true, downloading: false, quantization: null },
      { id: 'wespeaker_en_voxceleb_resnet34_LM.onnx', role: 'embedding', path: '/models/emb.onnx', bytes: 6_000_000, ready: false, downloading: false, quantization: null },
    ]
  })
  await page.getByRole('button', { name: words.models, exact: true }).click()
  await expect(page.getByRole('heading', { name: words.speechModels })).toBeVisible({ timeout: 3000 })
  await expect(page.getByRole('heading', { name: words.diarizationModels })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'sherpa-onnx-pyannote-segmentation-3-0' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'wespeaker_en_voxceleb_resnet34_LM.onnx' })).toBeVisible()
})

test('suggest current meetings before starting a recording', async ({ page }) => {
  await page.getByText(meeting.title, { exact: true }).first().waitFor()
  await page.evaluate(() => {
    const now = Date.now()
    const item = window.testHarness.snapshot.events[0]
    item.start = new Date(now - 10 * 60_000).toISOString()
    item.end = new Date(now + 20 * 60_000).toISOString()
  })
  await page.getByRole('button', { name: words.startRecording }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByLabel(words.pickEvent)).toBeVisible()
  await expect(dialog.getByLabel(words.title)).toHaveValue('Launch planning')
  await expect(dialog.getByLabel(words.attendees)).toHaveValue('Alex')
  await dialog.getByRole('button', { name: words.startRecording }).click()
  await expect.poll(async () => page.evaluate(() => window.testHarness.calls.find((call) => call.name === 'recordStart')?.fields)).toMatchObject({
    metadata: { event_key: meeting.id, title: 'Launch planning', attendees: ['Alex'] },
  })
})
