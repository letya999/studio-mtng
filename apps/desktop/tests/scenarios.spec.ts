import { expect, test } from '@playwright/test'
import { messages as words } from '../src/shared/i18n'
import { detectedCall, driveFolder, finished, job, meeting, pendingJob } from './desktopFixture'
import type {} from './harness'

test.beforeEach(async ({ page }) => {
  await page.goto('/tests/harness.html')
  await page.evaluate(() => window.testHarness.render('App'))
})

test('Advanced settings display Chrome connection status and copy the full setup', async ({ page }) => {
  await page.evaluate(() => {
    window.testHarness.snapshot.extension_path = 'C:\\Studio\\resources\\meet-extension'
    window.testHarness.emitStudioEvent({ event: 'sync', data: {} })
  })
  await page.getByRole('navigation', { name: words.workspace }).getByRole('button', { name: words.settings }).click()
  await page.getByRole('button', { name: words.advancedSettings, exact: true }).click()
  await expect(page.getByRole('status').filter({ hasText: words.chromeWaiting })).toBeVisible()
  await expect(page.getByText('C:\\Studio\\resources\\meet-extension', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: words.copyKey, exact: true }).click()
  expect(await page.evaluate(() => window.testHarness.calls.find(({ name }) => name === 'extension')?.fields))
    .toEqual({ action: 'setup' })
  await page.evaluate(() => {
    window.testHarness.snapshot.chrome_connected = true
    window.testHarness.emitStudioEvent({ event: 'sync', data: {} })
  })
  await expect(page.getByRole('status').filter({ hasText: words.chromeConnected })).toBeVisible()
})

test('a new calendar match updates the open call dialog and dismiss stays dismissed', async ({ page }) => {
  await page.evaluate((call) => {
    window.testHarness.snapshot.calls = [{ ...call, meetings: [], without_event: true }]
    window.testHarness.emitStudioEvent({ event: 'detected', data: { id: call.id, state: 'active' } })
  }, detectedCall)
  const prompt = page.getByRole('dialog', { name: words.callRecordTitle })
  await expect(prompt.getByText(words.callNoMeeting)).toBeVisible()
  await page.evaluate((call) => {
    window.testHarness.snapshot.calls = [{ ...call, exact_match: true, meetings: [call.meetings[0]] }]
    window.testHarness.emitStudioEvent({ event: 'sync', data: {} })
  }, detectedCall)
  await expect(prompt.getByRole('combobox', { name: words.callPickMeeting })).toHaveValue(meeting.id)
  await prompt.getByRole('button', { name: words.cancel, exact: true }).click()
  await page.evaluate(() => window.testHarness.emitStudioEvent({ event: 'sync', data: {} }))
  await expect(prompt).toBeHidden()
  expect(await page.evaluate(() => window.testHarness.calls.some(({ name }) => name === 'recordDetected'))).toBe(false)
  await page.evaluate(() => window.testHarness.emitStudioEvent({
    event: 'browserCallRequested', data: { id: 'call-one' },
  }))
  await expect(prompt).toBeVisible()
  await expect(prompt.getByRole('combobox', { name: words.callPickMeeting })).toHaveValue(meeting.id)
})

test('choose a detected calendar event, see active audio, and send its materials to the chosen account', async ({ page }) => {
  await page.goto('/tests/harness.html')
  await page.evaluate(({ call, folder }) => {
    const { snapshot } = window.testHarness
    snapshot.calls = [call]
    snapshot.destinations.push(folder)
    snapshot.accounts.push({ id: folder.account, email: 'other@example.test', name: 'QA', full_drive: false })
    const event = snapshot.events[0]
    snapshot.settings.calendar_drive = { [event.account + '/' + event.calendar]: {
      folder: folder.id, destinations: { transcript: folder.id },
    } }
    return window.testHarness.render('App')
  }, { call: detectedCall, folder: driveFolder })
  const prompt = page.getByRole('dialog', { name: words.callRecordTitle })
  await prompt.getByRole('combobox', { name: words.callPickMeeting }).selectOption(meeting.id)
  await prompt.getByRole('button', { name: words.startRecording, exact: true }).click()
  await expect(prompt).toBeHidden()
  await expect(page.getByText('Fixture draft text')).toHaveCount(0)
  await expect.poll(() => page.evaluate(() => window.testHarness.calls.some(({ name }) => name === 'widget.open'))).toBe(true)
  await page.evaluate(() => window.testHarness.render('MeetingWidget'))
  const widget = page.getByRole('region', { name: words.meetingPanel, exact: true })
  await expect(widget).toContainText(meeting.title)
  await expect(page.getByText('Fixture draft text')).toBeVisible()
  await expect(widget.getByRole('link', { name: 'Release link' })).toBeVisible()
  await widget.getByRole('button', { name: 'Markdown', exact: true }).click()
  await widget.getByRole('textbox', { name: words.editAgenda }).fill('## Launch agenda\n\n- [ ] Check audio before export')
  await widget.getByRole('button', { name: words.agendaRich }).click()
  await widget.getByRole('checkbox', { name: 'Check audio before export' }).click()
  await widget.getByRole('button', { name: words.downloadAgenda }).click()
  await expect.poll(() => page.evaluate(() => window.testHarness.calls.find(({ name }) => name === 'widget.file')?.fields?.markdown))
    .toContain('- [x] Check audio before export')
  await widget.getByRole('button', { name: words.meetingNotes, exact: true }).click()
  await widget.getByRole('button', { name: words.markMoment }).click()
  await widget.getByRole('button', { name: words.meetingNotes, exact: true }).last().click()
  await page.getByLabel(words.meetingNote).fill('Check the audio at this point')
  await page.getByRole('button', { name: words.saveNote }).click()
  await expect(widget.getByText('Check the audio at this point', { exact: true })).toBeVisible()
  await widget.getByRole('button', { name: words.stopRecording, exact: true }).click()
  await expect(widget.getByRole('status').filter({ hasText: words.meetingRecordingEnded })).toBeVisible()
  await expect(widget.getByRole('button', { name: words.downloadAgenda })).toBeVisible()
  expect(await page.evaluate(() => window.testHarness.calls.find(({ name }) => name === 'recordStop')?.fields))
    .toEqual({ id: job.id })
  await widget.getByRole('button', { name: words.close, exact: true }).click()
  await expect(widget).toBeHidden()
  await page.getByRole('navigation', { name: words.workspace }).getByRole('button', { name: words.library }).click()
  await page.getByText(job.title, { exact: true }).first().click()
  const archived = page.getByRole('tabpanel', { name: words.meetingDetailsTab })
  await expect(archived.getByText('Check the audio at this point', { exact: true })).toBeVisible()
  await archived.locator('summary').filter({ hasText: words.meetingAgenda }).click()
  await expect(archived.getByRole('heading', { name: 'Launch agenda' })).toBeVisible()
  await expect(archived.getByText('Check audio before export')).toBeVisible()
  await page.getByRole('tab', { name: 'Files', exact: true }).click()
  const control = page.getByRole('button', { name: words.calendarDriveUpload })
  const confirmation = page.getByRole('checkbox', { name: /other@example.test/ })
  await expect(control).toBeDisabled()
  await confirmation.check()
  await confirmation.uncheck()
  await expect(control).toBeDisabled()
  await confirmation.check()
  await control.click()
  await expect(page.getByRole('button', { name: words.openInDrive })).toBeVisible()
  await expect(page.getByRole('region', { name: words.drive }).getByText('Synthetic QA · other@example.test').last()).toBeVisible()
})

test('meeting panel can start a recording and close while capture continues', async ({ page }) => {
  await page.evaluate(() => {
    window.testHarness.snapshot.recording = { active: false, backend: 'native', started: '' }
    return window.testHarness.render('MeetingWidget')
  })
  await page.getByRole('button', { name: words.meetingPanel, exact: true }).click()
  const widget = page.getByRole('region', { name: words.meetingPanel, exact: true })
  await expect(widget.getByRole('status')).toHaveText(words.meetingRecordingIdle)
  await widget.getByRole('button', { name: words.startRecording, exact: true }).click()
  await expect(widget.getByRole('button', { name: words.stopRecording, exact: true })).toBeVisible()
  await widget.getByRole('button', { name: words.close, exact: true }).click()
  await expect(widget).toBeHidden()
  expect(await page.evaluate(() => window.testHarness.snapshot.recording?.active)).toBe(true)
})

test('calendar keeps cached meetings visible and groups failed calendars under one retry', async ({ page }) => {
  await page.goto('/tests/harness.html')
  await page.evaluate(() => {
    const { snapshot } = window.testHarness
    const older = new Date(Date.now() - 100 * 60_000).toISOString()
    snapshot.calendars = snapshot.calendars.map((calendar, index) => ({ ...calendar, last_synced_at: older,
      ...(index <= 1 ? { sync_error: 'network' as const } : {}) }))
    return window.testHarness.render('App')
  })
  const banner = page.getByRole('region', { name: words.refreshCalendar })
  await expect(banner.getByRole('status')).toHaveText(words.calendarNetworkError)
  await expect(banner.getByText(words.calendarLastSynced)).toHaveCount(2)
  await expect(banner.getByText(words.calendarLastSynced).first()).toBeHidden()
  await expect(page.getByText(meeting.title, { exact: true })).toBeVisible()
  await banner.getByRole('button', { name: words.retry }).click()
  await expect.poll(() => page.evaluate(() => window.testHarness.calls.some(({ name }) => name === 'sync'))).toBe(true)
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
      { ...original, id: 'shared-copy', account: '2', calendar: 'line', occurrence: 'launch-occurrence',
        start: at('11:00'), end: at('12:00'),
        meeting_url: 'https://telemost.yandex.ru/j/123456789', attendees: ['Alex', 'Dana', 'Pat', 'Fourth attendee'] },
      { ...original, start: at('11:00'), end: at('12:00'), occurrence: 'launch-occurrence' },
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
  await dialog.getByRole('button', { name: words.editMeetingTags }).click()
  const tags = dialog.getByRole('dialog', { name: words.editMeetingTags })
  await tags.getByRole('searchbox', { name: words.findTag }).fill('Planning')
  await tags.getByRole('button', { name: words.createTag + ' «Planning»' }).click()
  await tags.getByRole('button', { name: words.save }).click()
  await expect(dialog.getByRole('button', { name: 'Planning', exact: true })).toBeVisible()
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

test('follow a Devin summary in Tasks from running through failure, retry and completion', async ({ page }) => {
  await page.getByRole('button', { name: words.library, exact: true }).click()
  await page.getByRole('button', { name: /Launch recording/ }).click()
  await page.getByRole('tab', { name: words.summaryTask, exact: true }).click()
  await page.getByRole('button', { name: words.sendSummary }).click()
  await page.getByLabel(words.chooseAgent).selectOption('cli:devin')
  await page.getByLabel(words.summaryComment).fill('Show owners')
  await page.getByRole('button', { name: words.summarySend }).click()
  await expect(page.getByRole('dialog')).toBeHidden()
  const detail = page.locator('.item-detail')
  await expect(detail.getByText(words.summaryRunning)).toBeVisible()
  await expect(page.getByRole('button', { name: words.inbox + ' 1', exact: true })).toBeVisible()
  await page.evaluate(() => window.testHarness.finishSummary('failed'))
  await expect(detail.getByText('Devin CLI rejected the model.')).toBeVisible()
  await detail.getByRole('button', { name: words.rowActions }).click()
  await detail.getByRole('menuitem', { name: words.retry }).click()
  await expect(page.getByLabel(words.chooseAgent)).toHaveValue('cli:devin')
  await page.getByRole('button', { name: words.summarySend }).click()
  await expect(detail.getByText(words.summaryRunning)).toBeVisible()
  await page.evaluate(() => window.testHarness.finishSummary('ready'))
  await expect(page.locator('.record-entry')).toHaveCount(0)
  await expect(page.getByRole('button', { name: words.inbox, exact: true })).toBeVisible()
  await page.getByRole('button', { name: words.library, exact: true }).click()
  await page.getByRole('button', { name: /Launch recording/ }).click()
  await page.getByRole('tab', { name: words.summaryTask, exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Launch decisions' })).toBeVisible()
  await expect(page.getByRole('row', { name: 'Ship on Tuesday Alex' })).toBeVisible()
})

test('save calendar details for an automatically queued recording and relink it from Library', async ({ page }) => {
  await page.evaluate(({ id, actual }) => {
    const { snapshot, emitStudioEvent } = window.testHarness
    snapshot.jobs = snapshot.jobs.map((item) => item.id === id
      ? { ...item, state: 'running', origin: 'native', title: 'Screen recording' } : item)
    snapshot.events.push({ ...actual, id: 'rescheduled-review', title: 'Review meeting', attendees: ['Dana'] })
    emitStudioEvent({ event: 'recorded', data: { id } })
  }, { id: pendingJob.id, actual: meeting })
  const card = page.getByRole('dialog', { name: words.editMeeting })
  await card.getByLabel(words.pickEvent).selectOption(meeting.id)
  await card.getByRole('button', { name: words.save, exact: true }).click()
  await expect(page.getByRole('heading', { name: meeting.title })).toBeVisible()
  await expect(page.locator('.item-detail')).toContainText('Alex')
  expect(await page.evaluate(() => window.testHarness.calls.filter((call) => call.name === 'queue'))).toEqual([])

  await page.getByRole('button', { name: words.library, exact: true }).click()
  const row = page.locator('.record-entry').filter({ hasText: job.title })
  await row.getByRole('button', { name: words.rowActions }).click()
  await row.getByRole('menuitem', { name: words.changeCalendarEvent }).click()
  const relink = page.getByRole('dialog', { name: words.changeCalendarEvent })
  await relink.getByLabel(words.pickEvent).selectOption('rescheduled-review')
  await relink.getByRole('button', { name: words.save, exact: true }).click()
  await expect(relink).toBeHidden()
  await row.getByRole('button', { name: /Launch recording/ }).click()
  await expect(page.locator('.item-detail')).toContainText('Dana')
  await row.getByRole('button', { name: words.rowActions }).click()
  await row.getByRole('menuitem', { name: words.showLinkedMeeting }).click()
  await expect(page.getByRole('dialog', { name: 'Review meeting' })).toBeVisible()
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

test('export a copy by default and require a separate confirmation to move the original', async ({ page }) => {
  await page.evaluate(() => { window.studio!.choose = async () => '/target/transcripts' })
  await page.getByRole('button', { name: words.library, exact: true }).click()
  await page.getByRole('button', { name: /Launch recording/ }).click()
  await page.locator('.heading').getByRole('button', { name: words.rowActions }).click()
  await page.getByRole('menuitem', { name: words.exportFiles }).click()
  await page.locator('[data-export-kind=transcript]').getByRole('button', { name: words.chooseFolder }).click()
  await expect.poll(async () => page.evaluate(() => window.testHarness.calls.find((call) => call.name === 'export')?.fields))
    .toMatchObject({ id: 'a'.repeat(32), destination: 'local-transcript', move_original: false })
  expect(await page.evaluate(() => window.testHarness.calls.find((call) => call.name === 'localFolder')?.fields))
    .toEqual({ path: '/target/transcripts', kind: 'transcript' })
  await page.getByRole('dialog', { name: words.exportFiles }).getByRole('button', { name: words.later }).click()
  await page.getByRole('tab', { name: words.libraryFiles }).click()
  const transcript = page.locator('.file').filter({ hasText: '/test/launch.md' })
  await transcript.getByRole('button', { name: words.moveOriginal }).click()
  const confirm = page.getByRole('dialog', { name: words.moveOriginal })
  await expect(confirm).toContainText(words.moveOriginalDetail)
  await confirm.getByRole('button', { name: words.chooseFolder }).click()
  await expect.poll(() => page.evaluate(() => window.testHarness.calls.filter((call) => call.name === 'export').at(-1)?.fields))
    .toMatchObject({ id: job.id, destination: 'local-transcript', move_original: true })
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
  await article.getByRole('tab', { name: words.transcript, exact: true }).click()
  await article.getByRole('button', { name: words.transcriptBySpeaker }).click()
  await article.getByRole('button', { name: words.speakerGroupsMode }).click()
  await article.getByRole('heading', { name: /Speaker 1/ }).getByRole('button').click()
  await article.getByRole('button', { name: new RegExp(words.assignGroup) }).click()
  const assign = article.getByRole('dialog', { name: new RegExp(words.assignGroup) })
  await assign.getByRole('searchbox').fill('alex@example.test')
  await assign.getByRole('button', { name: /Alexandra/ }).click()
  await expect(article.getByRole('heading', { name: /Alexandra/ })).toBeVisible()
  await page.getByRole('button', { name: words.people, exact: true }).click()
  await page.getByRole('searchbox', { name: words.personSearch }).fill('ALEXANDRA  example.test')
  await page.getByRole('button', { name: 'Alexandra', exact: true }).click()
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

test('finish voice recognition in place and copy the resolved speaker', async ({ page }) => {
  await page.evaluate(() => {
    const app = window.testHarness
    app.transcript.job.diarization_state = 'ready'
    app.snapshot.people = [{ id: 'alex', name: 'Alex Alexander' }]
    Object.defineProperty(navigator.clipboard, 'writeText', {
      configurable: true, value: async (text: string) => { app.calls.push({ name: 'clipboard', fields: { text } }) },
    })
  })
  await page.getByRole('button', { name: words.library, exact: true }).click()
  await page.getByRole('button', { name: /Launch recording/ }).click()
  await page.getByRole('tab', { name: words.transcript, exact: true }).click()
  await page.getByRole('button', { name: words.copyUtterances, exact: true }).click()
  const clipboard = () => page.evaluate(() =>
    window.testHarness.calls.filter((entry) => entry.name === 'clipboard').at(-1)?.fields?.text)
  await expect.poll(clipboard).toBe('Ship on Tuesday.')
  await page.getByRole('button', { name: words.transcriptBySpeaker }).click()
  await page.getByRole('button', { name: words.recognizeSpeakers }).click()
  await expect(page.getByText(words.recognizingSpeakers, { exact: true })).toBeVisible()
  await page.evaluate(() => {
    window.testHarness.transcript.job.overrides = { 0: 'Old name' }
    window.testHarness.transcript.segments[0].person_id = 'alex'
    window.testHarness.finishRecognition()
  })
  await expect(page.getByText(words.recognizingSpeakers, { exact: true })).toBeHidden()
  await expect(page.getByRole('button', { name: 'Alex Alexander' })).toBeVisible()
  await page.getByRole('button', { name: words.copyTimedUtterances }).click()
  await expect.poll(clipboard).toBe('[00:00 – 00:30] Alex Alexander: Ship on Tuesday.')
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
  const recordingRow = page.locator('.record-entry').filter({ hasText: job.title })
  await expect(recordingRow.getByText('Release', { exact: true })).toHaveAttribute('data-color', 'sage')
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

test('filter library recordings by several exact tags', async ({ page }) => {
  await page.evaluate(({ first, second }) => {
    const data = window.testHarness.snapshot
    data.jobs = [first, { ...first, id: second.id, title: 'Operations recording' }]
    data.recording_tags = { [first.id]: ['Release'], [second.id]: ['Release', 'Ops'] }
  }, { first: job, second: pendingJob })
  await page.getByRole('button', { name: words.library, exact: true }).click()
  await page.getByRole('button', { name: words.filterByTags, exact: true }).click()
  const filter = page.getByRole('dialog', { name: words.filterByTags })
  await filter.getByRole('checkbox', { name: 'Release' }).check()
  await expect(page.getByRole('button', { name: /Launch recording/ })).toBeVisible()
  await filter.getByRole('checkbox', { name: 'Ops' }).check()
  await expect(page.getByRole('button', { name: /Operations recording/ })).toBeVisible()
  await expect(page.getByRole('button', { name: /Launch recording/ })).toHaveCount(0)
  await filter.getByRole('button', { name: words.close }).click()
  await page.getByRole('button', { name: words.removeTagFilter + ' · Ops' }).click()
  await expect(page.getByRole('button', { name: /Launch recording/ })).toBeVisible()
  await page.getByLabel(words.searchTitle).fill('Missing')
  await expect(page.getByText(words.noRecordingTagMatches)).toBeVisible()
})


test('edit recording tags and rename a tag across recordings', async ({ page }) => {
  await page.evaluate(({ first, second }) => {
    window.testHarness.snapshot.recording_tags = { [first]: ['Release'], [second]: ['Release', 'Ops'] }
    window.testHarness.snapshot.tag_catalog = ['Release', 'Ops']
  }, { first: job.id, second: pendingJob.id })
  await page.getByRole('button', { name: words.library, exact: true }).click()
  await page.getByRole('button', { name: /Launch recording/ }).click()
  const editor = page.locator('.recording-tags')
  await editor.getByRole('button', { name: words.editRecordingTags }).click()
  const picker = editor.getByRole('dialog', { name: words.editRecordingTags })
  await picker.getByRole('searchbox', { name: words.findTag }).fill('Discard')
  await picker.getByRole('button', { name: words.createTag + ' «Discard»' }).click()
  await picker.getByRole('button', { name: words.cancel }).click()
  await editor.getByRole('button', { name: words.editRecordingTags }).click()
  await expect(picker.getByRole('checkbox', { name: 'Discard' })).toHaveCount(0)
  await picker.getByRole('searchbox', { name: words.findTag }).fill('Offline')
  await picker.getByRole('button', { name: words.createTag + ' «Offline»' }).click()
  await picker.getByRole('checkbox', { name: 'Ops' }).check()
  await picker.getByRole('button', { name: words.save }).click()
  await expect(editor.getByRole('button', { name: 'Offline', exact: true })).toBeVisible()
  await expect.poll(async () => page.evaluate(() => window.testHarness.calls.find((call) => call.name === 'setRecordingTags')?.fields?.tags)).toEqual(['Release', 'Offline', 'Ops'])

  await page.getByRole('button', { name: words.filterByTags, exact: true }).click()
  const filter = page.getByRole('dialog', { name: words.filterByTags })
  await filter.getByRole('checkbox', { name: 'Release' }).check()
  await filter.getByRole('button', { name: words.close }).click()
  await editor.getByRole('button', { name: words.editRecordingTags }).click()
  await picker.getByRole('button', { name: words.editTag + ' · Release' }).click()
  await editor.getByLabel(words.newTagName).fill('Launch')
  await editor.getByRole('button', { name: words.renameTag }).click()
  await picker.getByRole('button', { name: words.close }).click()
  await expect(editor.getByRole('button', { name: 'Launch', exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: words.removeTagFilter + ' · Launch' })).toBeVisible()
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
