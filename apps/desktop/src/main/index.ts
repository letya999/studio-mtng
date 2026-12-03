import { join } from 'node:path'
import { writeFile } from 'node:fs/promises'
import {
  app, BrowserWindow, clipboard, desktopCapturer, dialog, globalShortcut, ipcMain, Menu, nativeImage, protocol, screen,
  safeStorage, session, shell, Tray,
} from 'electron'
import type { DictationCommand, FileKind, MeetingSummary, Snapshot, StudioEvent } from '../shared/contracts'
import { args, command, data, Engine } from './engine'
import { Diagnostics, persistentEvent, safeError } from './diagnostics'
import { DictationTrace, type TracedDictationUpdate } from './dictationTrace'
import { wavResponse } from './media'
import { wordsFor } from '../shared/i18n'
import { NativeCapture } from './nativeCapture'
import { openLink } from './openLink'
import { startMcpControl } from './mcpControl'
import { launchMedia, mediaExtensions } from './mediaLaunch'
import { SummaryCommands } from './summaries'

let main: BrowserWindow | undefined
let panel: BrowserWindow | undefined
let dictation: BrowserWindow | undefined
let dictationPosition: { x: number; y: number } | undefined
let dictationSession: symbol | undefined
let warmedDictationModel: string | undefined
let dictationIdle: ReturnType<typeof setTimeout> | undefined
let tray: Tray | undefined
let quitting = false
let snapshot: Snapshot | undefined
let trayState = ''
let refreshing = false
let recordingCommand = false
let quitAfterRecording = false
let pcmProbe: 'permission' | 'active' | undefined
let closeMcp: (() => void) | undefined
const capture = new NativeCapture()
const deferred: StudioEvent[] = []
const dictationEngine = new Engine(() => {}, () => {}, '--dictation-worker')

const methods = new Set([
  'snapshot', 'liveSnapshot', 'preferences', 'recordStart', 'recordStop', 'obsTest', 'importMedia', 'preview', 'queue',
  'cancel', 'importHistory', 'match', 'transcript', 'names', 'people', 'addPerson', 'preload', 'authorize', 'cancelAuthorize',
  'disconnect', 'sync', 'folders', 'driveFolder', 'localFolder', 'export', 'detector',
  'meetingFile', 'attachMeetingFile', 'suggestMeetingFiles', 'setOAuthClient', 'setEventTags', 'setRecordingTags', 'renameRecordingTag',
  'recordMetadata', 'recordingStatus', 'inspectMediaBatch', 'submitTranscriptionBatch', 'batchStatus', 'tasks', 'locateSource', 'linkMeeting', 'rediarize', 'summarySettings', 'saveSummaryPrompt', 'saveSummaryAgent', 'summaryDefault', 'removeSummaryItem',
  'summarize', 'openSummary', 'summaryMarkdown', 'promptHistory', 'openPromptDirectory', 'downloadPrompt',
])
const icon = join(app.getAppPath(), 'resources', 'icon.png')
const liveIcon = join(app.getAppPath(), 'resources', 'icon-recording.png')
const diagnostics = new Diagnostics(join(data, 'logs'))
const dictationTrace = new DictationTrace(join(data, 'logs'))
const dictationCompact = { width: 212, height: 61 }
const dictationExpanded = { width: 420, height: 236 }
const jobId = (value: unknown) => typeof value === 'string' && /^[a-f0-9]{32}$/.test(value)
  ? value : undefined
const engine = new Engine((event) => {
  const { id, stage, model, errorType, message } = event.data
  const failed = ['jobFailed', 'failure', 'googleAuthFailed', 'speakerSuggestionFailed'].includes(event.event)
  const level = failed ? 'error' : 'info'
  if (persistentEvent(event.event, level)) {
    diagnostics.write('system', event.event, {
      job: jobId(id), stage, model, errorType,
      message: failed && message ? safeError(message) : undefined,
    }, level)
  }
  if (event.event === 'jobStage') return
  if (event.event === 'transcribed' && event.data.summarize === true && typeof event.data.id === 'string') {
    void summaries.auto(event.data.id).catch(() => {})
  }
  if (!dictationSession && ['recorded', 'transcribed', 'jobFailed'].includes(event.event)) {
    showMain()
  }
  if (main?.webContents.isLoading()) deferred.push(event)
  else main?.webContents.send('studio:event', event)
  panel?.webContents.send('studio:event', event)
}, (reason) => {
  if (!quitting) diagnostics.write('system', 'engine.disconnected', { errorType: reason.name }, 'error')
})

async function checkKeyStorage() {
  if (process.platform === 'linux' && safeStorage.getSelectedStorageBackend() === 'basic_text'
    || !await safeStorage.isAsyncEncryptionAvailable()) {
    throw new Error('Unlock the operating system key store before saving or using an API key.')
  }
}

const summaries = new SummaryCommands(engine, {
  encrypt: async (value) => {
    await checkKeyStorage()
    return (await safeStorage.encryptStringAsync(value)).toString('base64')
  },
  decrypt: async (value) => {
    await checkKeyStorage()
    try { return (await safeStorage.decryptStringAsync(Buffer.from(value, 'base64'))).result }
    catch { throw new Error('The API key could not be decrypted. Replace it in AI Agents.') }
  },
})

async function runCommand(method: string, fields: Record<string, unknown> = {}) {
  switch (method) {
    case 'snapshot': return currentSnapshot()
    case 'liveSnapshot': return currentSnapshot(true)
    case 'recordStart': return record(true, fields)
    case 'recordStop': return record(false)
    case 'recordMetadata': return updateRecordingMetadata(fields)
    case 'recordingStatus': return recordingStatus(String(fields.id ?? ''))
    case 'summarySettings': return summaries.settings()
    case 'saveSummaryAgent': return summaries.save(fields)
    case 'summaryDefault': return summaries.setDefault(fields)
    case 'summarize': return summaries.summarize(fields, false)
    case 'openPromptDirectory': {
      const path = await engine.call<string>('promptDirectory')
      const error = await shell.openPath(path)
      if (error) throw new Error(error)
      return
    }
    case 'downloadPrompt': {
      const prompt = await engine.call<{ filename: string; body: string }>('getSummaryPrompt', { id: fields.id })
      const options = { defaultPath: prompt.filename, filters: [{ name: 'Markdown', extensions: ['md'] }] }
      const result = main ? await dialog.showSaveDialog(main, options) : await dialog.showSaveDialog(options)
      if (!result.canceled && result.filePath) await writeFile(result.filePath, prompt.body, 'utf8')
      return
    }
    case 'openSummary': {
      const item = await engine.call<MeetingSummary | null>('getSummary', { id: fields.id })
      if (!item?.available || !item.path) throw new Error('The Markdown summary is missing.')
      const error = await shell.openPath(item.path)
      if (error) shell.showItemInFolder(item.path)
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
    if (!['snapshot', 'liveSnapshot'].includes(method)) diagnostics.write('system', method, {
      job: jobId(parameters?.id), errorType: (cause as Error).name,
      message: ['authorize', 'obsTest'].includes(method) && cause instanceof Error
        ? safeError(cause.message) : undefined,
    }, 'error')
    throw cause
  }
}

async function currentSnapshot(light = false) {
  const result = await engine.call<Snapshot>(light ? 'liveSnapshot' : 'snapshot')
  const own = capture.active?.started
  const obsMeta = (result.obs as { capture_id?: string; metadata?: Record<string, unknown> })
  result.recording = {
    active: Boolean(own || result.obs.recording),
    started: own || result.obs.started,
    backend: own ? 'native' : result.obs.recording ? 'obs' : result.settings.capture_backend ?? 'native',
    id: own ? capture.active?.id : obsMeta.capture_id,
    metadata: own ? capture.active?.metadata : obsMeta.metadata,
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

async function record(start: boolean, fields: Record<string, unknown> = {}) {
  if (start && (pcmProbe || dictationSession)) throw new Error('Stop dictation or the microphone test before recording.')
  if (recordingCommand) return recordingStatus()
  recordingCommand = true
  try {
    if (!start && capture.active) {
      const outcome = await capture.stop()
      if (outcome?.id) await engine.call('nativeFinished', { id: outcome.id })
      if (outcome?.problem) throw outcome.problem
      return recordingStatus(outcome?.id ?? '')
    }
    const fresh = await currentSnapshot()
    const metadata = cleanMetadata(fields)
    if (start && fresh.recording?.active) {
      if (Object.keys(metadata).length) await updateRecordingMetadata(metadata)
      return recordingStatus()
    }
    if (start && fresh.recording?.backend === 'native') {
      showMain()
      if (!main) throw new Error('Open the main window to start recording.')
      const mode = fresh.settings.capture_mode ?? 'screen'
      await capture.start(main.webContents, fresh.paths.recordings, mode,
                          mode === 'screen' && process.platform === 'win32', metadata)
    } else if (!start && fresh.obs.recording) {
      await engine.call('obsStop')
    } else if (start) {
      await engine.call('obsStart', { metadata })
    }
    const status = await recordingStatus()
    if (start && status.active) {
      const event = { event: 'recordingStarted', data: { id: status.id } }
      if (main?.webContents.isLoading()) deferred.push(event)
      else main?.webContents.send('studio:event', event)
      panel?.webContents.send('studio:event', event)
    }
    return status
  } finally {
    recordingCommand = false
    void refreshTray()
  }
}

protocol.registerSchemesAsPrivileged([
  { scheme: 'studio-media', privileges: { standard: true, secure: true, stream: true } },
])

function createWindow(view = 'workspace', start = false) {
  const voice = view === 'dictation'
  const compact = view !== 'workspace'
  const window = new BrowserWindow({
    width: voice ? dictationCompact.width : compact ? 312 : 1380,
    height: voice ? dictationCompact.height : compact ? 193 : 875,
    minWidth: voice ? dictationCompact.width : compact ? 312 : 820,
    minHeight: voice ? dictationCompact.height : compact ? 193 : 565,
    frame: !compact,
    alwaysOnTop: compact,
    focusable: !voice,
    resizable: !compact,
    skipTaskbar: compact,
    autoHideMenuBar: true,
    backgroundColor: '#eff1f4',
    show: false,
    icon,
    webPreferences: {
      preload: join(__dirname, '../preload/index.js'),
      contextIsolation: true,
      sandbox: true,
      nodeIntegration: false,
      backgroundThrottling: compact,
    },
  })
  window.webContents.setWindowOpenHandler(() => ({ action: 'deny' }))
  window.webContents.on('render-process-gone', () => {
    if (capture.active?.owner === window.webContents) stopCapture()
  })
  window.webContents.on('will-navigate', (event) => event.preventDefault())
  const locale = snapshot?.settings.locale ?? 'en'
  const query = { view, locale, start: start ? 'yes' : 'no' }
  if (process.env.ELECTRON_RENDERER_URL) {
    const url = new URL(process.env.ELECTRON_RENDERER_URL)
    for (const [key, value] of Object.entries(query)) url.searchParams.set(key, value)
    void window.loadURL(url.href)
  } else {
    void window.loadFile(join(__dirname, '../renderer/index.html'), { query })
  }
  return window
}

function reclaimDictationModel() {
  clearTimeout(dictationIdle)
  dictationIdle = setTimeout(() => {
    if (!dictationSession && !quitting) void dictationEngine.call('unload').catch(() => {})
  }, 5 * 60_000)
  dictationIdle.unref()
}

function settleDictationSession(token: symbol, event: 'session.finish' | 'session.cancel') {
  if (dictationSession !== token) return
  dictationTrace.end(token, event)
  dictationSession = undefined
  if (quitting) return
  if (event === 'session.cancel') void dictationEngine.call('cancel').catch(() => {})
  reclaimDictationModel()
}

function closeDictationSession() {
  if (dictationSession) settleDictationSession(dictationSession, 'session.cancel')
}

function selectedDictationModel(state: Snapshot) {
  const models = state.models.filter((model) => model.role === 'dictation')
  const chosen = state.settings.dictation_model
  return chosen ? models.find((item) => item.id === chosen) : models.find((item) => item.ready)
}

function toggleDictation() {
  if (dictation) {
    if (!dictation.webContents.isLoading()) {
      dictation.webContents.send('studio:event', { event: 'dictationToggle', data: {} })
    }
    return
  }
  showDictation(true)
}

function showDictation(start: boolean) {
  if (dictation) return
  const widget = createWindow('dictation', start)
  dictation = widget
  const { workArea } = screen.getDisplayNearestPoint(dictationPosition ?? screen.getCursorScreenPoint())
  const [width, height] = widget.getSize()
  const x = dictationPosition?.x ?? workArea.x + Math.round((workArea.width - width) / 2)
  const y = dictationPosition?.y ?? workArea.y + workArea.height - height - 30
  widget.setPosition(Math.max(workArea.x, Math.min(x, workArea.x + workArea.width - width)),
                     Math.max(workArea.y, Math.min(y, workArea.y + workArea.height - height)))
  widget.once('ready-to-show', () => widget.showInactive())
  widget.on('close', () => {
    const [x, y] = widget.getPosition()
    dictationPosition = { x, y }
  })
  widget.on('closed', () => { dictation = undefined; closeDictationSession() })
  widget.webContents.on('render-process-gone', () => widget.close())
}

async function setDictationButton(show: boolean) {
  await engine.call('preferences', { values: { dictation_widget: show } })
  if (snapshot) snapshot.settings.dictation_widget = show
  if (show) showDictation(false)
  else dictation?.close()
  void refreshTray()
}

async function startDictation() {
  if (pcmProbe || capture.active || recordingCommand || dictationSession) {
    throw new Error('Stop the current recording or microphone test first.')
  }
  const token = Symbol('dictation')
  clearTimeout(dictationIdle)
  dictationSession = token
  dictationTrace.start(token)
  try {
    const draftOnly = dictation?.isFocused() ?? false
    dictation?.setFocusable(false)
    if (draftOnly) dictation?.blur()
    await dictationEngine.call('pin', { draftOnly })
    const fresh = await currentSnapshot(true)
    const model = selectedDictationModel(fresh)
    if (!model?.ready || model.downloading) throw new Error('Download and select a dictation model in Models.')
    if (dictationSession !== token) return
    warmedDictationModel = model.id
    dictationTrace.event(token, 'model.start', { model: model.id })
    const update = await tracedDictationCall(token, 'start', { model: model.id })
    return dictationSession === token ? { ...update, model: model.label ?? model.id } : undefined
  } catch (error) {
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
    return update
  } catch (error) {
    if (phase !== 'start') dictationTrace.event(token, phase + '.error', { message: safeError(String(error)) })
    throw error
  }
}

async function dictationCommand(action: DictationCommand, value: unknown) {
  switch (action) {
    case 'start': return startDictation()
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
      if (dictationSession && (value === 'microphone' || value === 'captureInterrupted' || value === 'cpuBacklog')) {
        dictationTrace.event(dictationSession, 'capture.problem', { reason: value })
      }
      return
    case 'resize': {
      if (!dictation || typeof value !== 'boolean') return
      const [x, y] = dictation.getPosition()
      const { workArea } = screen.getDisplayNearestPoint({ x, y })
      const { width, height } = value ? dictationExpanded : dictationCompact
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
      if (snapshot?.settings.dictation_widget) await setDictationButton(false)
      else dictation?.close()
      return
    default: throw new Error('Unknown dictation command.')
  }
}

function showMain() {
  panel?.hide()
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
    main.show()
    main.focus()
  }
}

function togglePanel() {
  diagnostics.write('ui', 'tray.toggle')
  if (panel?.isVisible()) { panel.hide(); return }
  if (!panel) {
    panel = createWindow('tray')
    panel.on('blur', () => panel?.hide())
  }
  if (!panel) return
  const anchor = tray?.getBounds()
  const display = anchor?.width ? screen.getDisplayMatching(anchor) : screen.getPrimaryDisplay()
  const work = display.workArea
  const x = Math.max(work.x, Math.min((anchor?.x ?? work.x + work.width) - 156,
                                     work.x + work.width - 320))
  const y = anchor?.y && anchor.y < work.y + work.height / 2
    ? Math.max(work.y + 6, anchor.y + 24) : work.y + work.height - 201
  panel.setPosition(Math.round(x), Math.round(y))
  panel.show()
}

async function refreshTray() {
  if (refreshing || quitting) return
  refreshing = true
  try {
    snapshot = await currentSnapshot(true)
    if (snapshot.settings.dictation_widget && !dictation) showDictation(false)
    const model = selectedDictationModel(snapshot)
    if (snapshot.settings.dictation_widget && model?.ready && !model.downloading
      && !dictationSession && model.id !== warmedDictationModel) {
      warmedDictationModel = model.id
      void dictationEngine.call('warm', { model: model.id }).catch(() => {})
      reclaimDictationModel()
    }
    const recording = Boolean(snapshot.recording?.active)
    const next = `${snapshot.obs.connected}/${recording}/${snapshot.settings.locale}/${snapshot.recording?.backend}/${snapshot.settings.dictation_widget}/${dictationTrace.enabled}`
    if (next === trayState) return
    trayState = next
    diagnostics.write('system', 'obs.state', { connected: snapshot.obs.connected, recording })
    const words = wordsFor(snapshot.settings.locale)
    tray?.setImage(nativeImage.createFromPath(recording ? liveIcon : icon).resize({ width: 18, height: 18 }))
    tray?.setToolTip(recording ? `studio-mtng · ${words.recording}` : 'studio-mtng')
    tray?.setContextMenu(Menu.buildFromTemplate([
      { label: recording ? words.stopRecording : words.startRecording, click: () => {
        const method = recording ? 'recordStop' : 'recordStart'
        diagnostics.write('ui', 'tray.' + method)
        void userCommand(method)
          .then(refreshTray).catch((error: Error) => {
            showMain()
            main?.webContents.send('studio:event', { event: 'failure', data: { message: error.message } })
          })
      } },
      { label: words.dictation, click: toggleDictation },
      { label: words.dictationButton, type: 'checkbox', checked: snapshot.settings.dictation_widget ?? false,
        click: (item) => { void setDictationButton(item.checked).catch(() => { trayState = ''; void refreshTray() }) } },
      { label: words.dictationTrace, type: 'checkbox', checked: dictationTrace.enabled,
        click: (item) => { dictationTrace.setEnabled(item.checked); trayState = ''; void refreshTray() } },
      { label: words.openStudio, click: () => { diagnostics.write('ui', 'tray.open'); showMain() } },
      { type: 'separator' },
      { label: words.quit, click: () => { diagnostics.write('ui', 'tray.quit'); app.quit() } },
    ]))
  } catch {
    // The workspace reports launch errors and retries on its next refresh.
  } finally { refreshing = false }
}

function stopCapture() {
  void userCommand('recordStop').catch((error: Error) => {
    main?.webContents.send('studio:event', { event: 'failure', data: { message: error.message } })
  })
}

function trusted(event: Electron.IpcMainInvokeEvent | Electron.IpcMainEvent) {
  if (event.sender !== main?.webContents && event.sender !== panel?.webContents) {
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
    if (capture.active || recordingCommand) {
      event.preventDefault()
      if (!quitAfterRecording) {
        quitAfterRecording = true
        const finish = setInterval(() => {
          if (recordingCommand) return
          clearInterval(finish)
          if (capture.active) void record(false).catch(() => undefined).finally(() => app.quit())
          else app.quit()
        }, 100)
      }
      return
    }
    quitting = true
    clearTimeout(dictationIdle)
    dictationTrace.setEnabled(false)
    closeMcp?.()
    globalShortcut.unregisterAll()
    dictationEngine.close()
    engine.close()
  })
  void app.whenReady().then(() => {
    diagnostics.write('system', 'app.started', { version: app.getVersion() })
    globalShortcut.register('CommandOrControl+Alt+Space', toggleDictation)
    session.defaultSession.setPermissionRequestHandler((contents, permission, callback, details) => {
      const recording = capture.active?.owner === contents
      const microphone = details.isMainFrame && permission === 'media' && 'mediaTypes' in details
        && details.mediaTypes?.length === 1 && details.mediaTypes[0] === 'audio'
      const probe = microphone && pcmProbe === 'permission' && contents === main?.webContents
      const voice = microphone && dictationSession && contents === dictation?.webContents
      if (probe) pcmProbe = 'active'
      const clipboardWrite = permission === 'clipboard-sanitized-write'
        && (contents === main?.webContents || contents === panel?.webContents)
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
    ipcMain.on('studio:capture-ended', (event) => {
      if (capture.active?.owner === event.sender) stopCapture()
    })
    ipcMain.handle('studio:pcm-probe', (event, start: boolean) => {
      if (event.sender !== main?.webContents || event.senderFrame !== event.sender.mainFrame
          || typeof start !== 'boolean') throw new Error('Invalid microphone test request.')
      if (start && (pcmProbe || dictationSession || capture.active || recordingCommand || snapshot?.recording?.active)) {
        throw new Error('Stop the current recording or microphone test before starting another.')
      }
      pcmProbe = start ? 'permission' : undefined
    })
    ipcMain.handle('studio:dictation', (event, action: DictationCommand, value: unknown) => {
      if (event.senderFrame !== event.sender.mainFrame) throw new Error('Invalid dictation window.')
      if (action === 'open') {
        trusted(event)
        toggleDictation()
        return
      }
      if (event.sender !== dictation?.webContents) throw new Error('Invalid dictation window.')
      return dictationCommand(action, value)
    })
    ipcMain.on('studio:ui-log', (event, action: unknown, control: unknown) => {
      if (event.sender !== main?.webContents && event.sender !== panel?.webContents) return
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
      trusted(event)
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
      const result = await userCommand('deleteTask', { id }) as { staged?: string }
      if (result.staged) {
        try { await shell.trashItem(result.staged) }
        catch {
          diagnostics.write('system', 'task.trash.pending', {
            job: jobId(id.split(':', 1)[0]),
          }, 'error')
        }
      }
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
    ipcMain.handle('studio:extension', async (event) => {
      trusted(event)
      const path = app.isPackaged ? join(process.resourcesPath, 'meet-extension')
        : join(app.getAppPath(), 'resources', 'meet-extension')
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
    tray.on('click', togglePanel)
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
  })
}
