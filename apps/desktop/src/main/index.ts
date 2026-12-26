import { basename, join, resolve } from 'node:path'
import { copyFile } from 'node:fs/promises'
import { app, BrowserWindow, dialog, protocol, safeStorage, shell } from 'electron'
import type { MeetingSummary, StudioEvent } from '../shared/contracts'
import { type DesktopHost, extensionPath, jobId, saveMarkdownFile } from './desktopHost'
import { registerDesktopIpc } from './desktopIpc'
import { Diagnostics, persistentEvent, safeError } from './diagnostics'
import { createDictation } from './dictation'
import { data, Engine } from './engine'
import { compactWidgetSize } from './floatingWindow'
import { startMcpControl } from './mcpControl'
import { launchMedia } from './mediaLaunch'
import { createPluginCommands } from './pluginCommands'
import { createRecording } from './recording'
import { SummaryCommands } from './summaries'
import { createTray } from './tray'

let main: BrowserWindow | undefined
let quitting = false
let closing = false
let closeMcp: (() => void) | undefined
const deferred: StudioEvent[] = []
const diagnostics = new Diagnostics(join(data, 'logs'))
const icon = join(app.getAppPath(), 'resources', 'icon.png')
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
  if (!closing && !voice.active && main?.isVisible() && !widget.window?.isVisible()
    && ['recorded', 'transcribed', 'jobFailed'].includes(event.event)) {
    showMain()
  }
  if (!closing && event.event === 'browserCallRequested') {
    if (event.data.recording) widget.show(true)
    else showMain()
  }
  sendToMain(event)
  if (event.event === 'detected' || event.event === 'sync') void tray.refresh()
}, (reason) => {
  if (!quitting) diagnostics.write('system', 'engine.disconnected', { errorType: reason.name }, 'error')
})

function sendToMain(event: StudioEvent) {
  if (main?.webContents.isLoading()) deferred.push(event)
  else main?.webContents.send('studio:event', event)
}

const host: DesktopHost = {
  engine, diagnostics, createWindow, showMain, sendToMain, userCommand,
  get main() { return main },
  get closing() { return closing },
  get quitting() { return quitting },
  refreshTray: () => tray.refresh(),
}
const voice = createDictation(host, (light) => currentSnapshot(light),
  () => Boolean(capture.active || recordingSession.command))
const recording = createRecording(host, voice, extensionPath)
const {
  capture, recordingSession, widget, currentSnapshot, recordingStatus, record, updateRecordingMetadata, stopCapture,
} = recording
const tray = createTray(host, voice, recording)

async function checkKeyStorage() {
  if (process.platform === 'linux' && safeStorage.getSelectedStorageBackend() === 'basic_text'
    || !await safeStorage.isAsyncEncryptionAvailable()) {
    throw new Error('Unlock the operating system key store before saving or using an API key.')
  }
}

const plugins = createPluginCommands(host)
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
}, plugins.harnessPlugins)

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
      const { values, result } = await voice.preferences(fields)
      if (host.snapshot && values) {
        Object.assign(host.snapshot.settings, values)
      }
      if (values?.theme) {
        voice.window?.webContents.send('studio:event', { event: 'themeChanged', data: { theme: values.theme } })
        widget.window?.webContents.send('studio:event', { event: 'themeChanged', data: { theme: values.theme } })
      }
      if (values?.dictation_widget) voice.show(false)
      if (typeof values?.meeting_panel_protected === 'boolean') widget.protect(values.meeting_panel_protected)
      return result
    }
    case 'dictationTrace':
      if (typeof fields.enabled !== 'boolean') throw new Error('Invalid dictation diagnostics setting.')
      voice.trace.setEnabled(fields.enabled)
      return voice.trace.enabled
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
    case 'previewStudioPlugin': return plugins.preview(fields)
    case 'cancelStudioPlugin': return plugins.cancel(fields)
    case 'installStudioPlugin': return plugins.install(fields)
    case 'removeStudioPlugin': return plugins.remove(fields)
    case 'openHarnessPackages': return plugins.openPackages()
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
  const locale = host.snapshot?.settings.locale ?? 'en'
  const query = { view, locale, theme: host.snapshot?.settings.theme ?? 'system', start: start ? 'yes' : 'no' }
  if (process.env.ELECTRON_RENDERER_URL) {
    const url = new URL(process.env.ELECTRON_RENDERER_URL)
    for (const [key, value] of Object.entries(query)) url.searchParams.set(key, value)
    void window.loadURL(url.href)
  } else {
    void window.loadFile(join(__dirname, '../renderer/index.html'), { query })
  }
  return window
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
    main.on('closed', () => { main = undefined; host.pcmProbe = undefined })
    main.webContents.on('render-process-gone', () => { host.pcmProbe = undefined })
  } else {
    if (main.isMinimized()) main.restore()
    main.show()
    main.focus()
  }
}

async function finishBeforeQuit() {
  if (closing) return
  closing = true
  try {
    const openRecording = await recordingSession.command?.result.catch(() => undefined) ?? host.snapshot?.recording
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

async function queueExternal(values: Record<string, unknown>) {
  const queued = await userCommand('submitTranscription', values) as { id: string; state: string }
  showMain()
  const event = { event: 'queuedExternal', data: { id: queued.id } }
  sendToMain(event)
  return queued
}

function queueFromLaunch(media: string) {
  void queueExternal({ media }).catch((error: Error) => {
    showMain()
    const event = { event: 'failure', data: { message: error.message } }
    sendToMain(event)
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
    voice.close()
    closeMcp?.()
    engine.close()
  })
  void app.whenReady().then(() => {
    if (process.platform === 'win32') app.setAppUserModelId('app.studiomtng.desktop')
    diagnostics.write('system', 'app.started', { version: app.getVersion() })
    void plugins.harnessPlugins.initialize().catch((error: Error) => diagnostics.write('system', 'harness.catalog.error',
      { errorType: error.name }, 'error'))
    voice.initialize()
    registerDesktopIpc(host, voice, recording)
    tray.initialize()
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
    void tray.refresh()
    setInterval(() => { void tray.refresh() }, 2200).unref()
    const recycleVerifiedVideo = async () => {
      if (closing || !host.snapshot?.settings.processing?.days) return
      try {
        const paths = await engine.call<string[]>('verifiedVideos')
        for (const path of paths) {
          if (!closing && host.snapshot?.settings.processing?.days) await shell.trashItem(path)
        }
      } catch {
        diagnostics.write('system', 'recording.retention.failed', {}, 'error')
      }
    }
    setTimeout(recycleVerifiedVideo, 60_000).unref()
    setInterval(recycleVerifiedVideo, 60 * 60_000).unref()
  })
}
