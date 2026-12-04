import { expect, test } from '@playwright/test'
import { messages as words } from '../src/shared/i18n'
import { job, meeting, pendingJob } from './desktopFixture'
import type {} from './harness'

test.beforeEach(async ({ page }) => {
  await page.goto('/tests/harness.html')
  await page.evaluate(() => window.testHarness.render('App'))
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

test('stop cancels dictation during cold startup without opening the microphone later', async ({ page }) => {
  await page.goto('/tests/harness.html')
  await page.evaluate(() => {
    window.testHarness.holdDictationModel()
    return window.testHarness.render('DictationWidget')
  })
  await expect(page.getByRole('status')).toHaveText(words.dictationLoading)
  const stop = page.getByRole('button', { name: words.stopRecording, exact: true })
  await stop.click()
  await expect(page.getByRole('button', { name: words.dictation, exact: true })).toBeEnabled()
  await page.evaluate(() => window.testHarness.releaseDictationModel())
  expect(await page.evaluate(() => window.testHarness.calls.map(({ name }) => name)
    .filter((name) => ['dictation.start', 'dictation.cancel', 'dictation.finish', 'pcmMicrophoneOpened'].includes(name))))
    .toEqual(['dictation.start', 'dictation.cancel'])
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
  await expect(page.getByRole('button', { name: words.dictation, exact: true })).toBeEnabled({ timeout: 1300 })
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
  await page.getByRole('button', { name: words.importMedia }).click()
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

test('save speaker names typed into the labeling dialog', async ({ page }) => {
  await page.getByRole('button', { name: words.library, exact: true }).click()
  await page.getByRole('button', { name: /Launch recording/ }).click()
  await page.locator('.heading').getByRole('button', { name: words.rowActions }).click()
  await page.getByRole('menuitem', { name: words.who }).click()
  await page.getByLabel(words.otherName).fill('Alexandra')
  await page.getByRole('dialog').getByRole('button', { name: words.saveNames }).click()
  await expect(page.getByRole('dialog')).toBeHidden()
  expect(await page.evaluate(() => window.testHarness.calls.find((call) => call.name === 'names')?.fields))
    .toMatchObject({ id: job.id, names: { SPEAKER_00: 'Alexandra' } })
  await expect(page.getByText('Alexandra', { exact: true }).first()).toBeVisible()
  await page.getByRole('button', { name: words.people, exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Alexandra' })).toBeVisible()
  await page.getByRole('region', { name: 'Alexandra' }).getByRole('button', { name: job.title }).click()
  await expect(page.locator('.speaker-label')).toHaveText('Alexandra')
  await page.locator('.heading').getByRole('button', { name: words.rowActions }).click()
  await page.getByRole('menuitem', { name: words.who }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByLabel(words.choosePerson)).toHaveValue('Alexandra')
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
  await page.getByRole('button', { name: /Launch planning/ }).click()
  await page.getByRole('button', { name: /Launch recording/ }).click()
  await expect(page.getByRole('heading', { name: 'Launch recording' })).toBeVisible()
  await expect(page.getByText('Ship on Tuesday.')).toBeVisible()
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
  await expect(editor.locator('.pill', { hasText: 'Launch' })).toBeVisible()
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
  await page.getByRole('button', { name: /Launch planning/ }).first().waitFor()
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
