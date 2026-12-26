import { basename, join, resolve } from 'node:path'
import { existsSync } from 'node:fs'
import { copyFile, writeFile } from 'node:fs/promises'
import {
  app, BrowserWindow, clipboard, desktopCapturer, dialog, globalShortcut, ipcMain, Menu, nativeImage, protocol, screen,
  safeStorage, session, shell, Tray,
} from 'electron'
import type { DictationCommand, DictationSize, FileKind, LiveTrack, MeetingPanel, MeetingSummary, MeetingWidgetCommand, MeetingWidgetState, Snapshot, StudioEvent, StudioPluginPreview, StudioPluginTarget } from '../shared/contracts'
import { args, command, data, Engine } from './engine'
import { Diagnostics, persistentEvent, safeError } from './diagnostics'
import { DictationTrace, type TracedDictationUpdate } from './dictationTrace'
import { dictationAccelerator } from './dictationShortcut'
import { wavResponse } from './media'
import { wordsFor } from '../shared/i18n'
import { NativeCapture } from './nativeCapture'
import { CallRecording, type CallStart } from './callRecording'
import { LiveMeeting } from './liveMeeting'
import { openLink } from './openLink'
import { HarnessPlugins } from './harnessPlugins'
import { reviewWasm } from './pluginReview'
import { startMcpControl } from './mcpControl'
import { launchMedia, mediaExtensions } from './mediaLaunch'
import { SummaryCommands } from './summaries'
import { compactWidgetSize, placeWidget, resizedWidget, trackWidgetPointer } from './floatingWindow'

let main: BrowserWindow | undefined
let dictation: BrowserWindow | undefined
let meetingWidget: BrowserWindow | undefined
let widgetRecording: Snapshot['recording']
let widgetExpanded = false
let widgetHidden = false
let widgetEndTime = 0
let widgetSize = { width: 950, height: 496 }
let widgetPosition: Electron.Point | undefined
let finishWidgetGesture: ((apply: boolean) => void) | undefined
let dictationPosition: { x: number; y: number } | undefined
let dictationSize: DictationSize = 'button'
let finishDictationDrag: ((apply: boolean) => void) | undefined
let dictationSession: symbol | undefined
let dictationStart: ReturnType<typeof startDictation> | undefined
let dictationPrefs: Snapshot['settings'] = {}
let firstDictationPacket: number | undefined
let firstDraft = false
let firstInsertion = false
const defaultDictationHotkey = 'Alt+CommandOrControl+Space'
let dictationHotkey = defaultDictationHotkey
let dictationHold = false
let changingHotkey = false
let holdPending = false
let holdDown = false
let warmedDictationModel: string | undefined
let tray: Tray | undefined
let quitting = false
let closing = false
let snapshot: Snapshot | undefined
let trayState = ''
let refreshing = false
let refreshPending = false
const recordingSession: {
  command?: { start: boolean; expected?: string; result: ReturnType<typeof recordingStatus> }
  pause?: Promise<void>
  notice: string
  live?: LiveMeeting
} = { notice: '' }
let pcmProbe: 'permission' | 'active' | undefined
let closeMcp: (() => void) | undefined
const capture = new NativeCapture()
const callRecording = new CallRecording()
const presentedCalls = new Set<string>()
let browserCapture = ''
const extensionPath = () => join(app.isPackaged ? process.resourcesPath : join(app.getAppPath(), 'resources'), 'meet-extension')
const deferred: StudioEvent[] = []
const diagnostics = new Diagnostics(join(data, 'logs'))
const dictationEngine = new Engine(diagnostics, () => {}, () => { warmedDictationModel = undefined }, '--dictation-worker')
const shortcutEngine = new Engine(diagnostics, () => {}, () => {}, '--shortcut-worker')

const methods = new Set([
  'configureProcessing', 'processHere',
  'snapshot', 'liveSnapshot', 'preferences', 'recordStart', 'recordDetected', 'recordStop', 'obsTest', 'importMedia', 'preview', 'queue',
  'cancel', 'importHistory', 'match', 'transcript', 'names', 'people', 'addPerson', 'preload', 'authorize', 'cancelAuthorize',
  'disconnect', 'sync', 'folders', 'driveFolder', 'localFolder', 'export', 'detector', 'calendarDrive', 'exportCalendar',
  'calendarPluginConnect', 'calendarConnection', 'calendarWrite', 'calendarLink',
  'calendarPluginAuthorize', 'calendarPluginAuthStatus', 'calendarPluginAuthCancel',
  'calendarRemoveConnection',
  'meetingFile', 'attachMeetingFile', 'suggestMeetingFiles', 'setOAuthClient', 'setEventTags', 'setRecordingTags', 'renameRecordingTag',
  'recordMetadata', 'recordingStatus', 'inspectMediaBatch', 'submitTranscriptionBatch', 'batchStatus', 'tasks', 'locateSource', 'linkMeeting', 'rediarize', 'summarySettings', 'saveSummaryPrompt', 'saveSummaryAgent', 'summaryDefault', 'removeSummaryItem',
  'meetingAnnotation',
  'summarize', 'openSummary', 'summaryMarkdown', 'promptHistory', 'openPromptDirectory', 'downloadPrompt',
  'importPromptFolder',
  'previewStudioPlugin', 'installStudioPlugin', 'removeStudioPlugin', 'cancelStudioPlugin', 'openHarnessPackages',
  'dictationTrace', 'importModel', 'refreshModelCatalog',
  'editTranscriptLine', 'editTranscriptLines', 'updatePerson', 'linkParticipant',
  'recognizeSpeakers', 'excludeVoiceExample',
  'setTagColor', 'downloadRecordingDocument', 'showLocalExport', 'removeDriveOriginal',
  'cancelTask', 'removeRecording', 'mergeRecordings',
])
const icon = join(app.getAppPath(), 'resources', 'icon.png')
const liveIcon = join(app.getAppPath(), 'resources', 'icon-recording.png')
const dictationTrace = new DictationTrace(join(data, 'logs'))
const dictationSizes = {
  button: compactWidgetSize,
  medium: { width: 280, height: 101 },
  large: { width: 420, height: 236 },
} satisfies Record<DictationSize, { width: number; height: number }>
const jobId = (value: unknown) => typeof value === 'string' && /^[a-f0-9]{32}$/.test(value)
  ? value : undefined
const engine = new Engine(diagnostics, (event) => {
  const { id, stage, model, errorType, message } = event.data
  const failed = ['jobFailed', 'failure', 'googleAuthFailed', 'speakerSuggestionFailed',
    'materialNamingFailed', 'calendarSyncFailed', 'summaryFailed', 'queueInterrupted'].includes(event.event)
  const level = failed ? 'error' : 'info'
  if (persistentEvent(event.event, level)) {
    diagnostics.write('system', event.event, {
      job: jobId(id), stage, model, errorType, state: event.event === 'detected' ? event.data.state : undefined,
      message: failed && message ? safeError(message) : undefined,
    }, level)
  }
  if (event.event === 'jobStage') return
  if (['transcribed', 'jobFailed', 'summaryDue'].includes(event.event)
    && event.data.summarize === true && typeof event.data.id === 'string') {
    void summaries.auto(event.data.id).catch(() => {})
  }
  if (!closing && !dictationSession && main?.isVisible() && !meetingWidget?.isVisible()
    && ['recorded', 'transcribed', 'jobFailed'].includes(event.event)) {
    showMain()
  }
  if (!closing && event.event === 'browserCallRequested') {
    if (event.data.recording) showMeetingWidget(true)
    else showMain()
  }
  if (main?.webContents.isLoading()) deferred.push(event)
  else main?.webContents.send('studio:event', event)
  if (event.event === 'detected' || event.event === 'sync') void refreshTray()
}, (reason) => {
  if (!quitting) diagnostics.write('system', 'engine.disconnected', { errorType: reason.name }, 'error')
})

async function checkKeyStorage() {
  if (process.platform === 'linux' && safeStorage.getSelectedStorageBackend() === 'basic_text'
    || !await safeStorage.isAsyncEncryptionAvailable()) {
    throw new Error('Unlock the operating system key store before saving or using an API key.')
  }
}

let selectedPlugin: { path: string; preview: StudioPluginPreview } | undefined
let pluginBusy = false
type InspectedPlugin = Omit<Extract<StudioPluginPreview, { type: 'calendar' }>, 'module'> & { wasm: string } |
  { type: 'harness'; manifest: Record<string, unknown>; digest: string; source: string }

const harnessPackageDirectory = join(app.isPackaged ? process.resourcesPath : join(app.getAppPath(), 'resources'),
  'harness-packages')
const harnessPlugins = new HarnessPlugins(join(data, 'harness-plugins'), harnessPackageDirectory,
  async (path) => {
    const inspected = await engine.call<InspectedPlugin>('inspectStudioPlugin', { path })
    if (inspected.type !== 'harness') throw new Error('The supplied package is not a harness.')
    return inspected.manifest
  }, existsSync(join(data, 'studio.sqlite3')))

function pluginTarget(fields: Record<string, unknown>): StudioPluginTarget {
  if ((fields.type !== 'calendar' && fields.type !== 'harness') || typeof fields.id !== 'string') {
    throw new Error('Choose an installed plugin.')
  }
  return { type: fields.type, id: fields.id }
}

async function pluginOperation<T>(action: () => Promise<T>): Promise<T> {
  if (pluginBusy) throw new Error('Wait for the current plugin operation to finish.')
  pluginBusy = true
  try { return await action() }
  finally { pluginBusy = false }
}
const summaries = new SummaryCommands(engine, {
  encrypt: async (value) => {
    await checkKeyStorage()
    return (await safeStorage.encryptStringAsync(value)).toString('base64')
  },
  decrypt: async (value) => {
    await checkKeyStorage()
    try { return (await safeStorage.decryptStringAsync(Buffer.from(value, 'base64'))).result }
    catch { throw new Error('The API key could not be decrypted. Replace it in Harnesses.') }
  },
}, harnessPlugins)

async function runCommand(method: string, fields: Record<string, unknown> = {}) {
  switch (method) {
    case 'cancelTask': {
      await engine.call(method, fields)
      if (typeof fields.id === 'string' && fields.id.endsWith(':summary')) {
        summaries.stop(fields.id.slice(0, -':summary'.length))
      }
      return
    }
    case 'removeRecording': {
      const paths = await engine.call<string[]>(method, fields)
      let recycleFailed = false
      for (const path of paths) {
        try { await shell.trashItem(path) }
        catch { recycleFailed = true }
      }
      if (recycleFailed) diagnostics.write('system', 'recording.trash.pending', {}, 'error')
      return { recycleFailed }
    }
    case 'snapshot': return currentSnapshot()
    case 'liveSnapshot': return currentSnapshot(true)
    case 'preferences': {
      let values = fields.values as Partial<Snapshot['settings']> | undefined
      const changesShortcut = values?.dictation_hotkey !== undefined || values?.dictation_hold !== undefined
      if (changesShortcut && changingHotkey) throw new Error('Wait for the shortcut change to finish.')
      let next = values?.dictation_hotkey ?? dictationHotkey
      const hold = values?.dictation_hold ?? dictationHold
      if (changesShortcut) {
        next = checkDictationHotkey(next, hold)
        values = { ...values, dictation_hotkey: next }
        fields = { ...fields, values }
        if (next !== dictationHotkey && !registerDictationHotkey(next)) {
          throw new Error(wordsFor(snapshot?.settings.locale).dictationShortcutConflict)
        }
        changingHotkey = true
      }
      let result: unknown
      try {
        result = await engine.call(method, fields)
        if (changesShortcut) {
          if (next !== dictationHotkey) globalShortcut.unregister(dictationHotkey)
          dictationHotkey = next
          dictationHold = hold
          if (hold) void shortcutEngine.call('ready').catch(() => {})
        }
      } catch (error) {
        if (changesShortcut && next !== dictationHotkey) globalShortcut.unregister(next)
        throw error
      } finally {
        if (changesShortcut) changingHotkey = false
      }
      if (snapshot && values) {
        Object.assign(snapshot.settings, values)
      }
      if (values?.theme) {
        dictation?.webContents.send('studio:event', { event: 'themeChanged', data: { theme: values.theme } })
        meetingWidget?.webContents.send('studio:event', { event: 'themeChanged', data: { theme: values.theme } })
      }
      if (values?.dictation_widget) showDictation(false)
      if (typeof values?.meeting_panel_protected === 'boolean') updateMeetingProtection(values.meeting_panel_protected)
      return result
    }
    case 'dictationTrace':
      if (typeof fields.enabled !== 'boolean') throw new Error('Invalid dictation diagnostics setting.')
      dictationTrace.setEnabled(fields.enabled)
      return dictationTrace.enabled
    case 'recordStart': return record(true, fields)
    case 'recordDetected': return record(true, {}, {
      id: String(fields.id ?? ''), event: String(fields.event ?? ''), automatic: false,
    })
    case 'recordStop': return record(false, {}, undefined, typeof fields.id === 'string' ? fields.id : undefined)
    case 'recordMetadata': return updateRecordingMetadata(fields)
    case 'meetingAnnotation': {
      const active = capture.active
      const recording = active?.started ? {
        id: active.id, started: active.started, metadata: active.metadata, elapsed: capture.elapsed(),
      } : (await currentSnapshot(true)).recording
      if (!recording?.started || !recording.id || recording.id !== fields.id) {
        throw new Error('The recording has ended. Start a recording before saving a meeting note.')
      }
      return engine.call('meetingAnnotation', { ...fields, id: recording.id,
        event: recording.metadata?.event_key ?? '', offset: Math.max(0,
          recording.elapsed ?? (Date.now() - Date.parse(recording.started)) / 1000) })
    }
    case 'recordingStatus': return recordingStatus(String(fields.id ?? ''))
    case 'summarySettings': return summaries.settings()
    case 'saveSummaryAgent': return summaries.save(fields)
    case 'summaryDefault': return summaries.setDefault(fields)
    case 'summarize': return summaries.summarize(fields, false)
    case 'previewStudioPlugin': return pluginOperation(async () => {
      selectedPlugin = undefined
      const target = fields.type === undefined ? undefined : pluginTarget(fields)
      let path: string
      if (fields.packaged === true && target?.type === 'harness') path = await harnessPlugins.packagePath(target.id)
      else {
        const options: Electron.OpenDialogOptions = { properties: ['openFile'],
          filters: [{ name: 'Studio plugin', extensions: ['stplug', 'studioplugin', 'studioharness'] }] }
        const result = main ? await dialog.showOpenDialog(main, options) : await dialog.showOpenDialog(options)
        if (result.canceled || !result.filePaths[0]) return null
        path = result.filePaths[0]
      }
      const inspected = await engine.call<InspectedPlugin>('inspectStudioPlugin', { path })
      if (target && (target.type !== inspected.type || target.id !== inspected.manifest.id)) {
        throw new Error('Choose a package for the plugin you are updating.')
      }
      let preview: StudioPluginPreview
      if (inspected.type === 'calendar') {
        const { wasm, ...metadata } = inspected
        preview = { ...metadata, module: await reviewWasm(wasm) }
      } else {
        const { environment, update, ...manifest } = await summaries.plugins.preview(inspected.manifest)
        preview = { type: 'harness', digest: inspected.digest, source: inspected.source, manifest, update, environment }
      }
      selectedPlugin = { path, preview }
      return preview
    })
    case 'cancelStudioPlugin':
      if (!pluginBusy && fields.digest === selectedPlugin?.preview.digest) selectedPlugin = undefined
      return
    case 'installStudioPlugin': return pluginOperation(async () => {
      const selected = selectedPlugin
      if (!selected || selected.preview.digest !== fields.digest) throw new Error('Choose the plugin again.')
      if (selected.preview.type === 'calendar' && selected.preview.module.problem) {
        throw new Error('The calendar module failed the plugin review.')
      }
      const { path, preview: { digest, update, type } } = selected
      const approve = fields.approve === true
      if (update.additions.length && !approve) throw new Error('Confirm the additional access to update the plugin.')
      if (type === 'calendar') {
        const { blocked: _, ...expected } = update
        await engine.call('calendarPluginInstall', { path, digest, approve, expected })
      } else {
        const checked = await engine.call<InspectedPlugin>('inspectStudioPlugin', { path, digest })
        await summaries.plugins.install(checked.manifest, approve, update)
      }
      selectedPlugin = undefined
    })
    case 'removeStudioPlugin': return pluginOperation(async () => {
      const target = pluginTarget(fields)
      selectedPlugin = undefined
      if (target.type === 'calendar') await engine.call('calendarPluginRemove', { plugin: target.id })
      else {
        const installed = (await summaries.plugins.list()).get(target.id)
        if (!installed) throw new Error('Choose an installed harness plugin.')
        await summaries.plugins.remove(target.id)
      }
    })
    case 'openHarnessPackages': {
      const issue = await shell.openPath(harnessPackageDirectory)
      if (issue) throw new Error(issue)
      return
    }
    case 'importPromptFolder': {
      const options: Electron.OpenDialogOptions = { properties: ['openDirectory'] }
      const result = main ? await dialog.showOpenDialog(main, options) : await dialog.showOpenDialog(options)
      if (result.canceled || !result.filePaths[0]) return null
      return engine.call('importPromptFolder', { path: result.filePaths[0] })
    }
    case 'openPromptDirectory': {
      const path = await engine.call<string>('promptDirectory')
      const error = await shell.openPath(path)
      if (error) throw new Error(error)
      return
    }
    case 'downloadPrompt': {
      const prompt = await engine.call<{ filename: string; body: string }>('getSummaryPrompt', { id: fields.id })
      return saveMarkdownFile(prompt.filename, prompt.body, main)
    }
    case 'openSummary': {
      const item = await engine.call<MeetingSummary | null>('getSummary', { id: fields.id })
      if (!item?.available || !item.path) throw new Error('The Markdown summary is missing.')
      const error = await shell.openPath(item.path)
      if (error) shell.showItemInFolder(item.path)
      return
    }
    case 'downloadRecordingDocument': {
      if (fields.kind === 'agenda') {
        const body = await engine.call<string>('recordingAgenda', { id: fields.id })
        return saveMarkdownFile('agenda.md', body, main)
      }
      if (fields.kind !== 'result' && fields.kind !== 'summary') throw new Error('Choose a transcript or summary.')
      const source = await engine.call<string>('location', { id: fields.id, kind: fields.kind })
      const options = { defaultPath: basename(source), filters: [{ name: 'Markdown', extensions: ['md'] }] }
      const target = main ? await dialog.showSaveDialog(main, options) : await dialog.showSaveDialog(options)
      if (!target.canceled && target.filePath && resolve(target.filePath) !== resolve(source)) {
        await copyFile(source, target.filePath)
      }
      return
    }
    case 'showLocalExport': {
      const path = await engine.call<string>('location', { id: fields.id, kind: 'source', destination: fields.destination })
      shell.showItemInFolder(path)
      return
    }
    default: return engine.call(method, fields)
  }
}

async function userCommand(method: string, parameters?: Record<string, unknown>) {
  const started = Date.now()
  try {
    const result = await runCommand(method, parameters)
    if (!['snapshot', 'liveSnapshot'].includes(method)) {
      const resultId = method === 'importMedia' ? (result as { id?: string })?.id : undefined
      diagnostics.write('system', method, { job: jobId(parameters?.id ?? resultId),
        durationMs: Date.now() - started })
    }
    return result
  } catch (cause) {
    const calendarProblem = method === 'calendarPluginConnect' && cause instanceof Error ? cause.message : ''
    const calendarReason = calendarProblem.startsWith('CalDAV rejected') ? 'credentials'
      : calendarProblem.includes('not allowed to access CalDAV') ? 'permission'
      : calendarProblem.startsWith('CalDAV discovery failed') ? 'discovery'
      : calendarProblem.includes('calendar tools') ? 'capabilities'
      : calendarProblem.includes('Sign in to the calendar again') ? 'authentication' : undefined
    if (!['snapshot', 'liveSnapshot'].includes(method)) diagnostics.write('system', method, {
      job: jobId(parameters?.id), errorType: (cause as Error).name,
      reason: calendarReason,
      message: ['authorize', 'obsTest', 'linkMeeting'].includes(method) && cause instanceof Error
        ? safeError(cause.message) : undefined,
    }, 'error')
    throw cause
  }
}

async function currentSnapshot(light = false) {
  const result = await engine.call<Snapshot>(light ? 'liveSnapshot' : 'snapshot')
  result.extension_path = extensionPath()
  result.dictation_trace = dictationTrace.enabled
  const own = capture.active?.started
  const obsMeta = (result.obs as { capture_id?: string; metadata?: Record<string, unknown> })
  result.recording = {
    active: Boolean(own || result.obs.recording),
    started: own || result.obs.started,
    backend: own ? 'native' : result.obs.recording ? 'obs' : result.settings.capture_backend ?? 'native',
    id: own ? capture.active?.id : obsMeta.capture_id,
    metadata: own ? capture.active?.metadata : obsMeta.metadata,
    mode: own ? capture.active?.mode : undefined,
    paused: own ? capture.active?.pausedAt !== undefined : result.obs.paused,
    elapsed: own ? capture.elapsed() : result.obs.elapsed,
    loopback: Boolean(own && capture.active?.mode === 'screen' && process.platform === 'win32'),
  }
  const owner = callRecording.owner
  result.meeting_widget_available = Boolean(widgetRecording?.id || (result.recording.active && result.recording.id))
  if (owner && owner.capture === result.recording.id) {
    result.recording.call = owner.call
    result.recording.client = owner.client
  }
  if (result.recording.active && result.recording.id) {
    result.recording.panel = await engine.call<MeetingPanel>('meetingPanel', {
      id: result.recording.id, event: result.recording.metadata?.event_key ?? '',
    })
  }
  if (own) result.recording.live = recordingSession.live?.snapshot(nativeElapsed()) ?? {
    state: result.settings.meeting_live === false ? 'disabled' : 'unavailable', lines: [],
  }
  for (const call of result.calls ?? []) {
    if (callRecording.hasRecording(call.id)) call.offer = false
    else if (!recordingSession.command && callRecording.hasAttempted(call.id)) call.auto_event = null
  }
  return result
}

function cleanMetadata(input: Record<string, unknown>) {
  const fields = input.metadata && typeof input.metadata === 'object'
    ? input.metadata as Record<string, unknown> : input
  const result: Record<string, unknown> = {}
  for (const key of ['title', 'description', 'meeting_url', 'event_key']) {
    if (typeof fields[key] === 'string' && fields[key]) result[key] = fields[key]
  }
  if (Array.isArray(fields.attendees)) result.attendees = fields.attendees.filter((x) => typeof x === 'string')
  if (typeof fields.summarize === 'boolean') result.summarize = fields.summarize
  return result
}

async function updateRecordingMetadata(fields: Record<string, unknown>) {
  const metadata = cleanMetadata(fields.metadata && typeof fields.metadata === 'object'
    ? fields.metadata as Record<string, unknown> : fields)
  if (capture.active && await capture.updateMetadata(metadata)) return metadata
  return engine.call('recordingMetadata', { metadata })
}

async function recordingStatus(id = '') {
  const fresh = await currentSnapshot()
  const captureId = id || fresh.recording?.id || ''
  const job = captureId
    ? fresh.jobs.find((item) => item.id === captureId || item.capture_id === captureId) : undefined
  return { ...(fresh.recording ?? { active: false }), id: captureId, job }
}

function nativeElapsed() {
  return capture.elapsed()
}

async function record(start: boolean, fields: Record<string, unknown> = {}, detected?: CallStart, expected?: string) {
  if (start && closing) throw new Error('Studio Meeting is closing.')
  if (start && (pcmProbe || dictationSession)) throw new Error('Stop dictation or the microphone test before recording.')
  if (recordingSession.command) {
    if (detected) throw new Error('Wait for the current recording command to finish.')
    if (recordingSession.command.start === start && recordingSession.command.expected === expected) return recordingSession.command.result
    await recordingSession.command.result
    return record(start, fields, detected, expected)
  }
  recordingSession.command = { start, expected, result: changeRecording(start, fields, detected, expected) }
  try {
    return await recordingSession.command.result
  } finally {
    recordingSession.command = undefined
    void refreshTray()
  }
}

async function changeRecording(start: boolean, fields: Record<string, unknown>, detected?: CallStart, expected?: string) {
  await recordingSession.pause?.catch(() => {})
  if (!start && capture.active) {
    if (expected && capture.active.id !== expected) return recordingStatus()
    if (widgetRecording?.id === capture.active.id) {
      widgetRecording.elapsed = nativeElapsed()
      if (recordingSession.live) widgetRecording.live = recordingSession.live.snapshot(widgetRecording.elapsed)
    }
    recordingSession.live?.stop()
    recordingSession.live = undefined
    const outcome = await capture.stop()
    if (outcome?.id) await engine.call('nativeFinished', { id: outcome.id })
    if (outcome?.problem) throw outcome.problem
    const status = await recordingStatus(outcome?.id ?? '')
    syncMeetingWidget(status)
    return status
  }
  const fresh = await currentSnapshot()
  if (expected && fresh.recording?.id !== expected) return recordingStatus()
  if (detected && (fresh.recording?.active || callRecording.hasRecording(detected.id))) {
    throw new Error('A recording is already active or was already made for this call.')
  }
  const metadata = detected ? await engine.call<Record<string, unknown>>('detectedRecording', detected) : cleanMetadata(fields)
  if (start && fresh.recording?.active) {
    if (Object.keys(metadata).length) await updateRecordingMetadata(metadata)
    return recordingStatus()
  }
  if (start) recordingSession.notice = ''
  if (start && fresh.recording?.backend === 'native') {
    const mode = fresh.settings.capture_mode ?? 'screen'
    if (!main || (detected?.automatic && mode === 'screen' && !main.isFocused())) showMain()
    if (!main) throw new Error('Open the main window to start recording.')
    const model = selectedDictationModel(fresh)
    const remote = fresh.settings.processing?.live === true
    if (fresh.settings.meeting_live !== false && (remote || (model?.ready && !model.downloading))) {
      const modelId = remote ? 'server' : model!.id
      recordingSession.live = new LiveMeeting(remote ? engine : dictationEngine, modelId, (event, value) => {
        diagnostics.write('system', 'meeting.live.' + event, { durationMs: value, model: modelId })
      }, remote)
    }
    try {
      await capture.start(main.webContents, fresh.paths.recordings, mode, mode === 'screen' && process.platform === 'win32',
        metadata, fresh.settings.audio_input, Boolean(recordingSession.live))
      const active = capture.active
      if (active?.started) syncMeetingWidget({
        active: true, id: active.id, backend: 'native', started: active.started, metadata: active.metadata,
        mode, loopback: mode === 'screen' && process.platform === 'win32',
      }, Boolean(detected), fresh.settings.meeting_panel_auto ?? true)
    } catch (error) {
      recordingSession.live?.stop()
      recordingSession.live = undefined
      throw error
    }
  } else if (!start && fresh.obs.recording) {
    await engine.call('obsStop', expected ? { capture_id: expected } : {})
  } else if (start) {
    const started = await engine.call<boolean>('obsStart', { metadata })
    if (detected && !started) throw new Error('OBS is already recording.')
  }
  const status = await recordingStatus()
  syncMeetingWidget(status, Boolean(detected), fresh.settings.meeting_panel_auto ?? true)
  if (detected && status.active && status.id) {
    const client = fresh.calls?.find((call) => call.id === detected.id)?.client ?? ''
    callRecording.started(detected.id, status.id, client, detected.automatic, detected.automatic && !metadata.event_key)
    diagnostics.write('system', 'callRecording.started', {
      client, automatic: detected.automatic, linked: Boolean(metadata.event_key),
    })
  }
  if (start && status.active) {
    const event = { event: 'recordingStarted', data: { id: status.id } }
    if (main?.webContents.isLoading()) deferred.push(event)
    else main?.webContents.send('studio:event', event)
  }
  return status
}

protocol.registerSchemesAsPrivileged([
  { scheme: 'studio-media', privileges: { standard: true, secure: true, stream: true } },
])

function createWindow(view: 'workspace' | 'dictation' | 'meeting' = 'workspace', start = false) {
  const floating = view !== 'workspace'
  const window = new BrowserWindow({
    width: floating ? compactWidgetSize.width : 1380,
    height: floating ? compactWidgetSize.height : 875,
    minWidth: floating ? compactWidgetSize.width : 820,
    minHeight: floating ? compactWidgetSize.height : 565,
    frame: !floating,
    alwaysOnTop: floating,
    focusable: view !== 'dictation',
    resizable: !floating,
    skipTaskbar: floating,
    autoHideMenuBar: true,
    transparent: floating,
    backgroundColor: floating ? '#00000000' : '#eff1f4',
    show: false,
    icon,
    webPreferences: {
      preload: join(__dirname, '../preload/index.js'),
      contextIsolation: true,
      sandbox: true,
      nodeIntegration: false,
      backgroundThrottling: false,
    },
  })
  window.webContents.setWindowOpenHandler(() => ({ action: 'deny' }))
  window.webContents.on('render-process-gone', () => {
    if (capture.active?.owner === window.webContents) stopCapture('renderer')
  })
  window.webContents.on('will-navigate', (event) => event.preventDefault())
  const locale = snapshot?.settings.locale ?? 'en'
  const query = { view, locale, theme: snapshot?.settings.theme ?? 'system', start: start ? 'yes' : 'no' }
  if (process.env.ELECTRON_RENDERER_URL) {
    const url = new URL(process.env.ELECTRON_RENDERER_URL)
    for (const [key, value] of Object.entries(query)) url.searchParams.set(key, value)
    void window.loadURL(url.href)
  } else {
    void window.loadFile(join(__dirname, '../renderer/index.html'), { query })
  }
  return window
}

function settleDictationSession(token: symbol, event: 'session.finish' | 'session.cancel') {
  if (dictationSession !== token) return
  dictationTrace.end(token, event)
  dictationSession = undefined
  dictationStart = undefined
  if (quitting) return
  if (event === 'session.cancel') void dictationEngine.call('cancel').catch(() => {})
}

function closeDictationSession() {
  if (dictationSession) settleDictationSession(dictationSession, 'session.cancel')
}

function selectedDictationModel(state: Snapshot) {
  const models = state.models.filter((model) => model.role === 'dictation')
  const chosen = state.settings.dictation_model
  return chosen ? models.find((item) => item.id === chosen) : models.find((item) => item.ready)
}

function warmDictationModel(state: Snapshot) {
  const model = selectedDictationModel(state)
    if (dictationSession || state.recording?.active || !model?.ready || model.downloading || model.id === warmedDictationModel) return
  warmedDictationModel = model.id
  void dictationEngine.call('warm', { model: model.id }).catch(() => {
    if (warmedDictationModel === model.id) warmedDictationModel = undefined
  })
}

function toggleDictation() {
  if (closing) return
  if (dictation) {
    showDictation(false)
    if (!dictation.webContents.isLoading()) {
      dictation.webContents.send('studio:event', { event: 'dictationToggle', data: {} })
    }
    return
  }
  showDictation(true)
}

function checkDictationHotkey(key: string, hold: boolean) {
  const words = wordsFor(snapshot?.settings.locale)
  const accelerator = dictationAccelerator(key, hold, process.platform)
  if (!accelerator) throw new Error(hold ? words.dictationHoldFunctionKey : words.dictationShortcutInvalid)
  return accelerator
}

function registerDictationHotkey(key: string) {
  try {
    return globalShortcut.register(key, () => {
      if (closing || key !== dictationHotkey) return
      if (!dictationHold) { toggleDictation(); return }
      if (holdPending || dictationSession) return
      holdPending = holdDown = true
      showDictation(false)
      if (!dictation?.webContents.isLoading()) {
        dictation?.webContents.send('studio:event', { event: 'dictationHoldStart', data: {} })
      }
      void shortcutEngine.call('watchRelease', { key: 0x6F + Number(key.slice(1)) }).finally(() => {
        holdPending = holdDown = false
        if (dictationSession) void dictationEngine.call('stopDelivery').catch(() => {})
        if (!dictation?.webContents.isLoading()) {
          dictation?.webContents.send('studio:event', { event: 'dictationHoldStop', data: {} })
        }
      }).catch(() => {})
    })
  } catch { return false }
}

function stopDictationDrag(apply = false) {
  finishDictationDrag?.(apply)
  finishDictationDrag = undefined
}

function startDictationDrag() {
  const widget = dictation
  if (!widget?.isVisible() || finishDictationDrag) return
  const [x, y] = widget.getPosition()
  finishDictationDrag = trackWidgetPointer(widget, 'move', { x, y, ...dictationSizes[dictationSize] })
}

function showDictation(start: boolean) {
  if (closing) return
  if (dictation) {
    if (!dictation.isVisible() && !dictation.webContents.isLoading()) dictation.showInactive()
    return
  }
  const widget = createWindow('dictation', start)
  dictation = widget
  dictationSize = 'button'
  const { workArea } = screen.getDisplayNearestPoint(dictationPosition ?? screen.getCursorScreenPoint())
  const { width, height } = dictationSizes[dictationSize]
  const x = dictationPosition?.x ?? workArea.x + Math.round((workArea.width - width) / 2)
  const y = dictationPosition?.y ?? workArea.y + workArea.height - height - 30
  widget.setBounds(placeWidget({ x, y }, width, height))
  widget.once('ready-to-show', () => widget.showInactive())
  widget.webContents.once('did-finish-load', () => {
    widget.webContents.send('studio:event', {
      event: 'themeChanged', data: { theme: snapshot?.settings.theme ?? 'system' },
    })
    if (holdDown) widget.webContents.send('studio:event', { event: 'dictationHoldStart', data: {} })
  })
  widget.on('close', () => {
    stopDictationDrag()
    const [x, y] = widget.getPosition()
    dictationPosition = { x, y }
  })
  widget.on('hide', () => stopDictationDrag())
  widget.on('closed', () => { dictation = undefined; closeDictationSession() })
  widget.webContents.on('render-process-gone', () => widget.close())
}

async function saveMarkdownFile(filename: string, body: string, parent?: BrowserWindow) {
  const options = { defaultPath: filename, filters: [{ name: 'Markdown', extensions: ['md'] }] }
  const result = parent ? await dialog.showSaveDialog(parent, options) : await dialog.showSaveDialog(options)
  if (!result.canceled && result.filePath) await writeFile(result.filePath, body, 'utf8')
}

function stopMeetingGesture(apply = false) {
  finishWidgetGesture?.(apply)
  finishWidgetGesture = undefined
  const bounds = meetingWidget?.getBounds()
  if (!bounds) return
  if (widgetExpanded) widgetSize = { width: bounds.width, height: bounds.height }
  widgetPosition = { x: bounds.x, y: bounds.y + bounds.height }
}

function resizeMeetingWidget(expanded: boolean) {
  const window = meetingWidget
  if (!window) return
  stopMeetingGesture()
  const { width, height } = expanded ? widgetSize : compactWidgetSize
  const bounds = window.getBounds()
  window.setBounds(placeWidget({ x: bounds.x, y: bounds.y + bounds.height - height }, width, height))
  widgetExpanded = expanded
  if (process.platform === 'win32') window.setSkipTaskbar(!expanded)
  if (expanded && window.isVisible()) window.focus()
}

function updateMeetingProtection(enabled: boolean) {
  if (process.platform === 'win32' || process.platform === 'darwin') meetingWidget?.setContentProtection(enabled)
}

function showMeetingWidget(expand = false) {
  if (closing) return
  widgetHidden = false
  if (meetingWidget) {
    if (expand && !widgetExpanded) resizeMeetingWidget(true)
    if (!meetingWidget.webContents.isLoading()) {
      if (expand) meetingWidget.show()
      else meetingWidget.showInactive()
    }
    return
  }
  const window = meetingWidget = createWindow('meeting')
  if (process.platform === 'win32') window.setAlwaysOnTop(true, 'screen-saver')
  updateMeetingProtection(snapshot?.settings.meeting_panel_protected ?? false)
  widgetExpanded = false
  const { workArea } = screen.getDisplayNearestPoint(widgetPosition ?? screen.getCursorScreenPoint())
  const { width, height } = compactWidgetSize
  const x = widgetPosition?.x ?? workArea.x + 32
  const bottom = widgetPosition?.y ?? workArea.y + workArea.height - 68
  window.setBounds(placeWidget({ x, y: bottom - height }, width, height))
  if (expand) resizeMeetingWidget(true)
  window.once('ready-to-show', () => {
    if (widgetHidden) return
    if (widgetExpanded) window.show()
    else window.showInactive()
  })
  window.on('hide', () => stopMeetingGesture())
  window.on('close', () => stopMeetingGesture())
  window.on('closed', () => { meetingWidget = undefined; widgetExpanded = false })
  window.webContents.on('render-process-gone', () => window.close())
}

function syncMeetingWidget(recording: Snapshot['recording'] | { active: false }, expand = false,
                           auto = snapshot?.settings.meeting_panel_auto) {
  if (!recording?.active || !recording.id) {
    if (widgetRecording?.active && !capture.active?.started) {
      widgetEndTime = widgetRecording.elapsed ?? meetingWidgetState().elapsed
      widgetRecording.active = false
      if (widgetRecording.live && widgetRecording.live.state !== 'disabled') {
        widgetRecording.live = { ...widgetRecording.live, state: 'ready',
          lines: widgetRecording.live.lines.map((line) => line.draft ? { ...line, draft: false, interrupted: true } : line) }
      }
    }
    return
  }
  const next = widgetRecording?.id !== recording.id
  widgetRecording = recording
  if (auto === false) return
  if (!closing && expand && (!widgetExpanded || !meetingWidget?.isVisible())) showMeetingWidget(true)
  else if (next && !closing && !meetingWidget?.isVisible()) {
    if (meetingWidget && widgetExpanded) resizeMeetingWidget(false)
    showMeetingWidget()
  }
}

function meetingWidgetState(): MeetingWidgetState {
  const recording = widgetRecording
  const windowState = { visible: meetingWidget?.isVisible() ?? false, expanded: widgetExpanded }
  if (!recording?.id) return { ...windowState, id: '', title: '', source: '', active: false, elapsed: 0 }
  const own = capture.active?.id === recording.id
  const elapsed = recording.active ? (own ? nativeElapsed()
    : recording.elapsed ?? Math.max(0, (Date.now() - Date.parse(recording.started)) / 1000)) : widgetEndTime
  const words = wordsFor(snapshot?.settings.locale)
  const source = recording.backend === 'obs' ? 'OBS' : recording.mode === 'microphone'
    ? words.captureMicrophone : recording.loopback ? words.captureWindowsLoopback : words.captureScreen
  return {
    ...windowState,
    id: recording.id,
    title: typeof recording.metadata?.title === 'string' ? recording.metadata.title : '',
    source, active: recording.active,
    elapsed, paused: own ? capture.active?.pausedAt !== undefined : recording.paused, notice: recordingSession.notice,
    live: (own && recordingSession.live?.snapshot(elapsed)) || recording.live,
  }
}

async function meetingWidgetCommand(command: MeetingWidgetCommand) {
  const window = meetingWidget
  const state = meetingWidgetState()
  if (!window) return
  const id = state.id
  const event = widgetRecording?.metadata?.event_key ?? ''
  switch (command.action) {
    case 'state': return state
    case 'agenda': return id ? engine.call('meetingAgendaSource', { id, event }) : undefined
    case 'start':
      if (!state.active) await userCommand('recordStart')
      return meetingWidgetState()
    case 'pause':
    case 'resume': {
      if (!id || command.id !== id || !state.active || recordingSession.command || recordingSession.pause) return state
      const paused = command.action === 'pause'
      recordingSession.pause = capture.active?.id === id
        ? capture.pause(paused) : engine.call<void>('obsPause', { capture_id: id, paused })
      try {
        await recordingSession.pause
        if (paused) callRecording.keepOpen(id)
        syncMeetingWidget(await recordingStatus())
        diagnostics.write('system', paused ? 'recording.paused' : 'recording.resumed', { job: id })
        return meetingWidgetState()
      } finally { recordingSession.pause = undefined }
    }
    case 'stop':
      if (id && command.id === id && state.active) await userCommand('recordStop', { id })
      return meetingWidgetState()
    case 'expand':
      if (typeof command.expanded === 'boolean') resizeMeetingWidget(command.expanded)
      return
    case 'gesture':
      if (command.phase === 'stop') stopMeetingGesture(true)
      else if (command.phase === 'start' && !finishWidgetGesture && window.isVisible()
        && (command.gesture === 'move' || (widgetExpanded && command.gesture === 'resize'))) {
        finishWidgetGesture = trackWidgetPointer(window, command.gesture)
      }
      return
    case 'resize': {
      const change = new Map([['ArrowLeft', [-20, 0]], ['ArrowRight', [20, 0]],
        ['ArrowUp', [0, -20]], ['ArrowDown', [0, 20]]]).get(command.direction)
      if (widgetExpanded && change) {
        window.setBounds(resizedWidget(window.getBounds(), change[0], change[1]))
        stopMeetingGesture()
      }
      return
    }
    case 'hide':
      widgetHidden = true
      window.hide()
      diagnostics.write('ui', 'meetingWidget.hidden')
      return
    case 'save':
      if (!id || command.id !== id || typeof command.markdown !== 'string' || command.markdown.length > 64_000) {
        throw new Error(wordsFor(snapshot?.settings.locale).meetingAgendaSaveError)
      }
      return engine.call('meetingAnnotation', { id, event, action: 'document', offset: state.elapsed, markdown: command.markdown })
    case 'annotate': {
      if (command.id !== id || !state.active || !['agenda', 'next', 'mark', 'note'].includes(command.kind)) {
        throw new Error(wordsFor(snapshot?.settings.locale).meetingRecordingEnded)
      }
      const { text, agenda, save_series } = command.fields ?? {}
      return engine.call('meetingAnnotation', { id, event, action: command.kind, offset: state.elapsed, text, agenda, save_series })
    }
    case 'download': {
      if (!id || command.id !== id) throw new Error(wordsFor(snapshot?.settings.locale).meetingAgendaDownloadError)
      const panel = await engine.call<MeetingPanel>('meetingPanel', { id, event })
      if (panel.markdown !== undefined) return saveMarkdownFile('agenda.md', panel.markdown, window)
      return
    }
  }
}

function armDictation() {
  if (closing || pcmProbe || capture.active || recordingSession.command || dictationSession || snapshot?.recording?.active) {
    diagnostics.write('system', 'dictation.start.blocked', { reason: 'captureBusy' })
    throw new Error('Stop the current recording or microphone test first.')
  }
  const token = Symbol('dictation')
  dictationSession = token
  firstDictationPacket = undefined
  firstDraft = firstInsertion = false
  dictationTrace.start(token)
  diagnostics.write('system', 'dictation.armed')
  return token
}

async function startDictation(token: symbol) {
  let phase = 'target'
  try {
    const draftOnly = !!(dictation?.isFocusable() && dictation.isFocused())
    dictation?.setFocusable(false)
    if (draftOnly) dictation?.blur()
    dictationTrace.event(token, 'field.pin', { draftOnly })
    await dictationEngine.call('pin', { draftOnly, method: dictationPrefs.dictation_delivery ?? 'direct' })
    if (dictationSession !== token) return
    phase = 'catalog'
    const fresh = await currentSnapshot(true)
    const model = selectedDictationModel(fresh)
    if (!model?.ready || model.downloading) throw new Error('Download and select a dictation model in Models.')
    if (dictationSession !== token) return
    warmedDictationModel = model.id
    phase = 'model'
    dictationTrace.event(token, 'model.start', { model: model.id })
    const update = await tracedDictationCall(token, 'start', {
      model: model.id, language: dictationPrefs.dictation_language,
      languages: dictationPrefs.dictation_languages,
      dictionary: dictationPrefs.dictation_dictionary,
    })
    if (dictationSession !== token) return
    diagnostics.write('system', 'dictation.ready', { model: model.id, target: update.target })
    return { ...update, model: update.model ?? model.label ?? model.id }
  } catch (error) {
    if (dictationSession !== token) return
    diagnostics.write('system', 'dictation.start.failed', { phase }, 'error')
    dictationTrace.event(token, 'start.error', { message: safeError(String(error)) })
    settleDictationSession(token, 'session.cancel')
    throw error
  }
}

async function tracedDictationCall(token: symbol, phase: 'start' | 'audio' | 'finish', args = {}) {
  try {
    const { trace, ...update } = await dictationEngine.call<TracedDictationUpdate>(phase, {
      ...args, trace: dictationTrace.accepts(token),
    })
    dictationTrace.update(token, phase, { ...update, trace })
    if (dictationSession === token && firstDictationPacket !== undefined) {
      const latencyMs = Math.round(performance.now() - firstDictationPacket)
      if (!firstDraft && (update.draft || update.confirmed)) {
        firstDraft = true
        diagnostics.write('system', 'dictation.firstDraft', { latencyMs })
      }
      if (!firstInsertion && update.inserted) {
        firstInsertion = true
        diagnostics.write('system', 'dictation.firstInsertion', { latencyMs })
      }
    }
    return update
  } catch (error) {
    if (phase !== 'start') dictationTrace.event(token, phase + '.error', { message: safeError(String(error)) })
    throw error
  }
}

async function dictationCommand(action: DictationCommand, value: unknown) {
  switch (action) {
    case 'drag':
      if (value === 'start') startDictationDrag()
      else if (value === 'stop') stopDictationDrag(true)
      return
    case 'arm': {
      const token = armDictation()
      let preferences
      try { preferences = { ...(snapshot ?? await currentSnapshot(true)).settings } }
      catch (error) { settleDictationSession(token, 'session.cancel'); throw error }
      if (dictationSession !== token) return
      dictationPrefs = preferences
      return { confirmed: '', draft: '', target: 'noField', capture: {
        input: dictationPrefs.audio_input ?? '', output: dictationPrefs.audio_output ?? '',
        signal: dictationPrefs.dictation_signal ?? true,
      } }
    }
    case 'start':
      if (dictationSession) return dictationStart ??= startDictation(dictationSession)
      return
    case 'firstPacket':
      if (dictationSession) firstDictationPacket ??= performance.now()
      return
    case 'settings': {
      showMain()
      const event = { event: 'dictationSettings', data: {} }
      if (main?.webContents.isLoading()) deferred.push(event)
      else main?.webContents.send('studio:event', event)
      return
    }
    case 'stopDelivery':
      if (dictationSession) await dictationEngine.call('stopDelivery')
      return
    case 'audio': {
      if (!dictationSession || !ArrayBuffer.isView(value) || Object.prototype.toString.call(value) !== '[object Float32Array]'
          || !value.byteLength || value.byteLength > 8192 * 4) throw new Error('Invalid dictation audio packet.')
      dictationTrace.audio(dictationSession, value as Float32Array)
      const pcm = Buffer.from(value.buffer, value.byteOffset, value.byteLength).toString('base64')
      return tracedDictationCall(dictationSession, 'audio', { pcm })
    }
    case 'finish': {
      if (!dictationSession) return
      const token = dictationSession
      try {
        const update = await tracedDictationCall(token, 'finish')
        settleDictationSession(token, 'session.finish')
        return update
      }
      catch (error) {
        settleDictationSession(token, 'session.cancel')
        throw error
      }
    }
    case 'target': return dictationEngine.call<TracedDictationUpdate>('target')
    case 'problem':
      if (dictationSession && (value === 'microphone' || value === 'captureInterrupted'
        || value === 'cpuBacklog' || value === 'finishTimeout')) {
        diagnostics.write('system', 'dictation.capture.problem', { reason: value }, 'error')
        dictationTrace.event(dictationSession, 'capture.problem', { reason: value })
      }
      return
    case 'resize': {
      if (!dictation || (value !== 'button' && value !== 'medium' && value !== 'large')) return
      dictationSize = value
      const [x, y] = dictation.getPosition()
      const { workArea } = screen.getDisplayNearestPoint({ x, y })
      const { width, height } = dictationSizes[value]
      dictation.setBounds({ width, height,
        x: Math.max(workArea.x, Math.min(x, workArea.x + workArea.width - width)),
        y: Math.max(workArea.y, Math.min(y, workArea.y + workArea.height - height)),
      })
      return
    }
    case 'edit': {
      if (!dictation || dictationSession || typeof value !== 'boolean') return
      const wasFocused = dictation.isFocused()
      dictation.setFocusable(value)
      if (value) dictation.focus()
      else if (wasFocused) dictation.blur()
      return
    }
    case 'cancel': closeDictationSession(); return
    case 'copy':
      if (typeof value !== 'string' || value.length > 40_000) throw new Error('Invalid dictation text.')
      clipboard.writeText(value)
      return
    case 'models': {
      showMain()
      const event = { event: 'dictationModels', data: {} }
      if (main?.webContents.isLoading()) deferred.push(event)
      else main?.webContents.send('studio:event', event)
      dictation?.close()
      return
    }
    case 'close':
      closeDictationSession()
      dictation?.setFocusable(false)
      dictation?.hide()
      return
    default: throw new Error('Unknown dictation command.')
  }
}

function showMain() {
  if (!main) {
    main = createWindow()
    main.once('ready-to-show', () => main?.show())
    main.webContents.once('did-finish-load', () => {
      for (const event of deferred.splice(0)) main?.webContents.send('studio:event', event)
    })
    main.on('close', (event) => {
      if (!quitting) { event.preventDefault(); main?.hide() }
    })
    main.on('closed', () => { main = undefined; pcmProbe = undefined })
    main.webContents.on('render-process-gone', () => { pcmProbe = undefined })
  } else {
    if (main.isMinimized()) main.restore()
    main.show()
    main.focus()
  }
}

async function refreshTray() {
  if (quitting) return
  if (refreshing) { refreshPending = true; return }
  refreshing = true
  try {
    snapshot = await currentSnapshot(true)
    warmDictationModel(snapshot)
    if (snapshot.settings.dictation_widget && !dictation) showDictation(false)
    if (!closing && !recordingSession.command && !dictationSession && !pcmProbe) {
      const action = callRecording.action(snapshot)
      if (action) {
        try {
          if ('stop' in action) {
            diagnostics.write('system', 'recording.autostop', { job: action.stop })
            await record(false, {}, undefined, action.stop)
          }
          else if ('link' in action) {
            const metadata = await engine.call<Record<string, unknown>>('detectedRecording', action.link)
            const current = capture.active?.metadata ?? snapshot.recording?.metadata
            if (!recordingSession.command && !current?.event_key && metadata.event_key) {
              if (current?.title !== callRecording.owner?.client) delete metadata.title
              await updateRecordingMetadata(metadata)
              callRecording.linked()
              diagnostics.write('system', 'callRecording.linked')
            }
          } else {
            callRecording.attempt(action.start.id)
            await record(true, {}, action.start)
          }
        } catch (error) {
          diagnostics.write('system', 'callRecording.failed', { message: safeError((error as Error).message) }, 'error')
          if ('link' in action) callRecording.linked()
          main?.webContents.send('studio:event', { event: 'failure', data: { message: (error as Error).message } })
        }
        snapshot = await currentSnapshot(true)
      }
    }
    const recording = snapshot.recording
    syncMeetingWidget(recording)
    const active = Boolean(recording?.active)
    const chromeCapture = active ? 'active:' + (recording?.call ?? '') : ''
    if (chromeCapture !== browserCapture) {
      await engine.call('browserCapture', { active, id: recording?.call ?? '' })
      browserCapture = chromeCapture
    }
    const calls = snapshot.calls ?? []
    for (const id of presentedCalls) {
      if (calls.some((call) => call.id === id && call.state !== 'ended')) continue
      presentedCalls.delete(id)
    }
    const offers = active || closing ? [] : calls.filter((call) => call.offer && call.state === 'active'
      && !callRecording.hasRecording(call.id))
    const prompts = offers.length === 1 && typeof offers[0].auto_event === 'string' ? [] : offers
    if (prompts.some((call) => !presentedCalls.has(call.id))) {
      for (const call of prompts) presentedCalls.add(call.id)
      showMain()
    }
    const words = wordsFor(snapshot.settings.locale)
    const offer = prompts.length > 0
    const title = typeof recording?.metadata?.title === 'string' ? recording.metadata.title : ''
    const next = JSON.stringify([snapshot.obs.connected, active, recording?.id, snapshot.settings.locale,
      recording?.backend, recording?.mode, title, offer])
    if (next === trayState) return
    trayState = next
    diagnostics.write('system', 'obs.state', { connected: snapshot.obs.connected, recording: active })
    const source = recording?.backend === 'obs' ? 'OBS' : recording?.mode === 'microphone'
      ? words.captureMicrophone : recording?.loopback ? words.captureWindowsLoopback : words.captureScreen
    tray?.setImage(nativeImage.createFromPath(active ? liveIcon : icon).resize({ width: 18, height: 18 }))
    tray?.setToolTip(active ? [words.recording, title, source].filter(Boolean).join(' · ') : 'studio-mtng')
    tray?.setContextMenu(Menu.buildFromTemplate([
      { label: active ? ['● ' + words.recording, title].filter(Boolean).join(' · ') : words.meetingRecordingIdle, enabled: false },
      { label: words.openMeetingPanel, click: () => showMeetingWidget(true) },
      { label: active ? words.stopRecording : words.startRecording, click: () => {
        const method = active ? 'recordStop' : 'recordStart'
        diagnostics.write('ui', 'tray.' + method)
        void userCommand(method, active ? { id: recording?.id } : undefined)
          .then(refreshTray).catch((error: Error) => {
            showMain()
            main?.webContents.send('studio:event', { event: 'failure', data: { message: error.message } })
          })
      } },
      ...(offer ? [{ label: words.callStarted, click: showMain }] : []),
      { type: 'separator' },
      { label: words.openStudio, click: showMain },
      { label: words.openDictation, click: () => showDictation(false) },
      { label: words.quit, click: () => { diagnostics.write('ui', 'tray.quit'); app.quit() } },
    ]))
  } catch {
    // The workspace reports launch errors and retries on its next refresh.
  } finally {
    refreshing = false
    if (refreshPending) { refreshPending = false; void refreshTray() }
  }
}

async function finishBeforeQuit() {
  if (closing) return
  closing = true
  try {
    const openRecording = await recordingSession.command?.result.catch(() => undefined) ?? snapshot?.recording
    if (capture.active || (openRecording?.active && openRecording.id)) {
      await record(false)
    }
    quitting = true
    app.quit()
  } catch (error) {
    closing = false
    showMain()
    const message = error instanceof Error ? error.message : String(error)
    main?.webContents.send('studio:event', { event: 'failure', data: { message } })
  }
}

function stopCapture(reason: string, continuing = false) {
  const active = capture.active
  if (!active || recordingSession.command?.start === false) return
  diagnostics.write('system', 'recording.inputEnded', { reason, continuing, job: active.id }, 'error')
  const words = wordsFor(snapshot?.settings.locale)
  recordingSession.notice = continuing ? words.recordingInputLost : words.recordingInterrupted
  if (continuing) return
  void userCommand('recordStop', { id: active.id }).catch((error: Error) => {
    main?.webContents.send('studio:event', { event: 'failure', data: { message: error.message } })
  })
}

function trusted(event: Electron.IpcMainInvokeEvent | Electron.IpcMainEvent) {
  if (event.sender !== main?.webContents) {
    throw new Error('Unknown studio-mtng window')
  }
}

async function queueExternal(values: Record<string, unknown>) {
  const queued = await userCommand('submitTranscription', values) as { id: string; state: string }
  showMain()
  const event = { event: 'queuedExternal', data: { id: queued.id } }
  if (main?.webContents.isLoading()) deferred.push(event)
  else main?.webContents.send('studio:event', event)
  return queued
}

function queueFromLaunch(media: string) {
  void queueExternal({ media }).catch((error: Error) => {
    showMain()
    const event = { event: 'failure', data: { message: error.message } }
    if (main?.webContents.isLoading()) deferred.push(event)
    else main?.webContents.send('studio:event', event)
  })
}

const initialMedia = launchMedia(process.argv.slice(process.defaultApp ? 2 : 1), process.cwd())
if (!app.requestSingleInstanceLock({ media: initialMedia })) app.quit()
else {
  app.on('second-instance', (_event, _argv, _directory, payload: unknown) => {
    showMain()
    if (payload && typeof payload === 'object' && 'media' in payload && typeof payload.media === 'string') {
      queueFromLaunch(payload.media)
    }
  })
  app.on('activate', showMain)
  app.on('before-quit', (event) => {
    if (!quitting) {
      event.preventDefault()
      void finishBeforeQuit()
      return
    }
    dictationTrace.setEnabled(false)
    closeMcp?.()
    globalShortcut.unregisterAll()
    dictationEngine.close()
    shortcutEngine.close()
    engine.close()
  })
  void app.whenReady().then(() => {
    if (process.platform === 'win32') app.setAppUserModelId('app.studiomtng.desktop')
    diagnostics.write('system', 'app.started', { version: app.getVersion() })
    void harnessPlugins.initialize().catch((error: Error) => diagnostics.write('system', 'harness.catalog.error',
      { errorType: error.name }, 'error'))
    registerDictationHotkey(dictationHotkey)
    void currentSnapshot(true).then(({ settings }) => {
      const hold = settings.dictation_hold ?? false
      const key = checkDictationHotkey(settings.dictation_hotkey ?? defaultDictationHotkey, hold)
      if (key === dictationHotkey || registerDictationHotkey(key)) {
        if (key !== dictationHotkey) globalShortcut.unregister(dictationHotkey)
        dictationHotkey = key
        dictationHold = hold
        if (hold) void shortcutEngine.call('ready').catch(() => {})
      }
    }).catch(() => {})
    session.defaultSession.setPermissionRequestHandler((contents, permission, callback, details) => {
      const recording = capture.active?.owner === contents
      const microphone = details.isMainFrame && permission === 'media' && 'mediaTypes' in details
        && details.mediaTypes?.length === 1 && details.mediaTypes[0] === 'audio'
      const probe = microphone && pcmProbe === 'permission' && contents === main?.webContents
      const voice = microphone && dictationSession && contents === dictation?.webContents
      if (probe) pcmProbe = 'active'
      const clipboardWrite = permission === 'clipboard-sanitized-write'
        && contents === main?.webContents
      callback(Boolean(voice || probe || clipboardWrite || (recording && (permission === 'display-capture'
        || (permission === 'media' && 'mediaTypes' in details
          && details.mediaTypes?.every((type) => type === 'audio'))))))
    })
    session.defaultSession.setDisplayMediaRequestHandler((request, callback) => {
      const owner = capture.active?.owner
      if (!owner || request.frame !== owner.mainFrame || capture.active?.mode !== 'screen') {
        callback({})
        return
      }
      void desktopCapturer.getSources({ types: ['screen'], thumbnailSize: { width: 0, height: 0 } })
        .then((sources) => {
          const source = sources.find((item) => item.display_id === String(screen.getPrimaryDisplay().id))
            ?? sources[0]
          callback(source ? { video: source,
            ...(request.audioRequested && process.platform === 'win32' ? { audio: 'loopback' } : {}) } : {})
        }).catch(() => callback({}))
    })
    ipcMain.handle('studio:capture-chunk', (event, chunk: Uint8Array) => {
      trusted(event)
      return capture.append(event.sender, chunk)
    })
    ipcMain.handle('studio:capture-live', (event, track: LiveTrack, pcm: Float32Array, offset: number) => {
      const active = capture.active
      if (!active || active.owner !== event.sender || event.senderFrame !== active.owner.mainFrame
        || (track !== 'microphone' && track !== 'call') || !(pcm instanceof Float32Array)
        || pcm.length !== 6400 || !Number.isFinite(offset) || offset < 0) return
      recordingSession.live?.audio(track, pcm, offset)
    })
    ipcMain.on('studio:capture-ended', (event, reason: unknown, continuing: unknown) => {
      if (capture.active?.owner === event.sender && event.senderFrame === event.sender.mainFrame
        && typeof reason === 'string' && ['recorder', 'write', 'screen', 'microphone', 'loopback'].includes(reason)) {
        stopCapture(reason, continuing === true && ['screen', 'microphone', 'loopback'].includes(reason))
      }
    })
    ipcMain.handle('studio:pcm-probe', (event, start: boolean) => {
      if (event.sender !== main?.webContents || event.senderFrame !== event.sender.mainFrame
          || typeof start !== 'boolean') throw new Error('Invalid microphone test request.')
      if (start && (pcmProbe || dictationSession || capture.active || recordingSession.command || snapshot?.recording?.active)) {
        throw new Error('Stop the current recording or microphone test before starting another.')
      }
      pcmProbe = start ? 'permission' : undefined
    })
    ipcMain.handle('studio:dictation', (event, action: DictationCommand, value: unknown) => {
      if (event.senderFrame !== event.sender.mainFrame) throw new Error('Invalid dictation window.')
      if (action === 'open') {
        trusted(event)
        showDictation(false)
        return
      }
      if (event.sender !== dictation?.webContents) throw new Error('Invalid dictation window.')
      return dictationCommand(action, value)
    })
    ipcMain.handle('studio:meeting-widget', (event, command: MeetingWidgetCommand) => {
      if (event.senderFrame !== event.sender.mainFrame || !command || typeof command !== 'object') {
        throw new Error('Invalid meeting widget request.')
      }
      if (command.action === 'open') {
        trusted(event)
        showMeetingWidget(true)
        return
      }
      if (event.sender !== meetingWidget?.webContents) throw new Error('Invalid meeting widget window.')
      return meetingWidgetCommand(command)
    })
    ipcMain.on('studio:ui-log', (event, action: unknown, control: unknown) => {
      if (event.sender !== main?.webContents) return
      if (typeof action === 'string' && ['click', 'change', 'submit', 'cancel'].includes(action)
        && typeof control === 'string' && /^[a-zA-Z0-9_.:-]{1,140}$/.test(control)) {
        diagnostics.write('ui', action, { control })
      }
    })
    ipcMain.handle('studio:logs', (event) => { trusted(event); return diagnostics.recent() })
    ipcMain.handle('studio:call', (event, method: string, args?: Record<string, unknown>) => {
      trusted(event)
      if (!methods.has(method)) throw new Error('Unknown desktop command')
      return userCommand(method, args)
    })
    ipcMain.handle('studio:choose', async (event, kind: FileKind, many = false) => {
      trusted(event)
      const filters = {
        oauth: [{ name: 'Google OAuth', extensions: ['json'] }],
        transcript: [{ name: 'Transcript', extensions: ['md', 'txt', 'srt', 'vtt', 'pdf', 'docx', 'csv'] }],
        media: [{ name: 'Audio / Video', extensions: mediaExtensions }],
        obs: [{ name: 'OBS Studio', extensions: process.platform === 'win32' ? ['exe'] : ['*'] }],
        agent: [{ name: 'CLI executable', extensions: process.platform === 'win32' ? ['exe', 'com'] : ['*'] }],
      }
      const options: Electron.OpenDialogOptions = kind === 'directory'
        ? { properties: ['openDirectory'] }
        : { properties: many ? ['openFile', 'multiSelections'] : ['openFile'], filters: filters[kind] }
      const owner = BrowserWindow.fromWebContents(event.sender)
      const result = owner ? await dialog.showOpenDialog(owner, options)
        : await dialog.showOpenDialog(options)
      diagnostics.write('ui', 'dialog.result', { kind, cancelled: result.canceled })
      return result.canceled ? (many ? [] : null) : many ? result.filePaths : result.filePaths[0]
    })
    ipcMain.handle('studio:open', (event, link: string) => {
      if (event.sender !== meetingWidget?.webContents || event.senderFrame !== event.sender.mainFrame) trusted(event)
      return openLink(link, (url) => shell.openExternal(url))
    })
    ipcMain.handle('studio:meeting-file', async (event, id: string) => {
      trusted(event)
      const path = await engine.call<string>('meetingFilePath', { id })
      const error = await shell.openPath(path)
      if (error) throw new Error(error)
    })
    ipcMain.handle('studio:remove-transcript', async (event, id: string) => {
      trusted(event)
      const staged = await userCommand('removeTranscript', { id }) as string | null
      if (staged) {
        try { await shell.trashItem(staged) }
        catch { diagnostics.write('system', 'transcript.trash.pending', { job: jobId(id) }, 'error') }
      }
    })
    ipcMain.handle('studio:delete-task', async (event, id: string) => {
      trusted(event)
      await userCommand('deleteTask', { id })
    })
    ipcMain.handle('studio:reveal', async (event, id: string, kind: 'source' | 'result' | 'summary') => {
      trusted(event)
      shell.showItemInFolder(await engine.call<string>('location', { id, kind }))
    })
    ipcMain.handle('studio:mcp', (event) => {
      trusted(event)
      return JSON.stringify({ mcpServers: {
        'studio-mtng': { command, args: [...args, '--mcp'] },
      } }, null, 2)
    })
    ipcMain.handle('studio:show', (event) => { trusted(event); showMain() })
    ipcMain.handle('studio:extension', async (event, action: unknown = 'open') => {
      trusted(event)
      const path = extensionPath()
      if (action === 'folder') { clipboard.writeText(path); return }
      if (action === 'setup') {
        const key = await engine.call<string>('detector')
        clipboard.writeText(JSON.stringify({ folder: path, key }))
        return
      }
      if (action !== 'open') throw new Error('Unknown Chrome extension action.')
      const error = await shell.openPath(path)
      if (error) throw new Error(error)
    })
    protocol.handle('studio-media', async (request) => {
      const url = new URL(request.url)
      if (!/^[a-f0-9]{32}$/.test(url.hostname) || !['/audio', '/preview'].includes(url.pathname)) {
        return new Response(null, { status: 404 })
      }
      try {
        const requestedTrack = Number(url.searchParams.get('track'))
        const track = url.searchParams.has('track') && Number.isInteger(requestedTrack)
          ? requestedTrack : undefined
        const audio = await engine.call<string | null>('media', {
          id: url.hostname, preview: url.pathname === '/preview', track,
        })
        if (audio) return await wavResponse(audio, request)
      } catch {
        diagnostics.write('system', 'media.unavailable', { job: url.hostname }, 'error')
      }
      return new Response(null, { status: 404 })
    })
    tray = new Tray(nativeImage.createFromPath(icon).resize({ width: 18, height: 18 }))
    tray.on('click', () => {
      if (capture.active?.started || snapshot?.recording?.active) showMeetingWidget(true)
      else showMain()
    })
    tray.setToolTip('studio-mtng')
    showMain()
    if (initialMedia) queueFromLaunch(initialMedia)
    void startMcpControl(data, async (method, values) => {
      if (method === 'submitTranscription') return queueExternal(values)
      if (['submitTranscriptionBatch', 'batchStatus', 'tasks', 'recordingStatus'].includes(method)) {
        return method === 'recordingStatus' ? recordingStatus(String(values.id ?? '')) : userCommand(method, values)
      }
      if (method === 'summarize') return summaries.summarize(values, true)
      if (method === 'summaryOptions') {
        const { agents, prompts, default_agent, default_prompt } = await summaries.settings()
        return { agents: agents.map(({ id, name, kind, model, reasoning, detected }) => ({
          id, name, kind, model, reasoning, detected,
        })), prompts: prompts.map(({ id, name }) => ({ id, name })), default_agent, default_prompt }
      }
      if (['getSummary', 'setSummary', 'materials'].includes(method)) return engine.call(method, values)
      await userCommand('recordStart', values)
      const info = (await currentSnapshot()).recording
      if (!info?.active) throw new Error('Recording did not start. Check studio-mtng recording settings.')
      return info
    }).then((close) => { if (quitting) close(); else closeMcp = close })
      .catch(() => diagnostics.write('system', 'mcp.control.unavailable', {}, 'error'))
    void refreshTray()
    setInterval(() => { void refreshTray() }, 2200).unref()
    const recycleVerifiedVideo = async () => {
      if (closing || !snapshot?.settings.processing?.days) return
      try {
        const paths = await engine.call<string[]>('verifiedVideos')
        for (const path of paths) {
          if (!closing && snapshot?.settings.processing?.days) await shell.trashItem(path)
        }
      } catch {
        diagnostics.write('system', 'recording.retention.failed', {}, 'error')
      }
    }
    setTimeout(recycleVerifiedVideo, 60_000).unref()
    setInterval(recycleVerifiedVideo, 60 * 60_000).unref()
  })
}
