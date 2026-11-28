import { join } from 'node:path'
import {
  app, BrowserWindow, desktopCapturer, dialog, ipcMain, Menu, nativeImage, protocol, screen,
  safeStorage, session, shell, Tray,
} from 'electron'
import type { FileKind, MeetingSummary, Snapshot, StudioEvent } from '../shared/contracts'
import { args, command, data, Engine } from './engine'
import { Diagnostics, safeError } from './diagnostics'
import { wavResponse } from './media'
import { wordsFor } from '../shared/i18n'
import { NativeCapture } from './nativeCapture'
import { openLink } from './openLink'
import { startMcpControl } from './mcpControl'
import { launchMedia, mediaExtensions } from './mediaLaunch'
import { SummaryCommands } from './summaries'

let main: BrowserWindow | undefined
let panel: BrowserWindow | undefined
let tray: Tray | undefined
let quitting = false
let snapshot: Snapshot | undefined
let trayState = ''
let refreshing = false
let recordingCommand = false
let quitAfterRecording = false
let closeMcp: (() => void) | undefined
const capture = new NativeCapture()
const deferred: StudioEvent[] = []

const methods = new Set([
  'snapshot', 'preferences', 'recordStart', 'recordStop', 'obsTest', 'importMedia', 'preview', 'queue',
  'cancel', 'importHistory', 'match', 'transcript', 'names', 'preload', 'authorize', 'cancelAuthorize',
  'disconnect', 'sync', 'folders', 'driveFolder', 'localFolder', 'export', 'detector',
  'meetingFile', 'attachMeetingFile', 'suggestMeetingFiles', 'setOAuthClient', 'setEventTags',
  'summarySettings', 'saveSummaryPrompt', 'saveSummaryAgent', 'summaryDefault', 'removeSummaryItem',
  'summarize', 'openSummary',
])
const icon = join(app.getAppPath(), 'resources', 'icon.png')
const liveIcon = join(app.getAppPath(), 'resources', 'icon-recording.png')
const diagnostics = new Diagnostics(join(data, 'logs'))
const jobId = (value: unknown) => typeof value === 'string' && /^[a-f0-9]{32}$/.test(value)
  ? value : undefined
const engine = new Engine((event) => {
  const { id, stage, model, errorType, message } = event.data
  const failed = ['jobFailed', 'failure', 'googleAuthFailed'].includes(event.event)
  diagnostics.write('system', event.event, {
    job: jobId(id), stage, model, errorType,
    message: ['jobFailed', 'googleAuthFailed'].includes(event.event) && message
      ? safeError(message) : undefined,
  }, failed ? 'error' : 'info')
  if (event.event === 'jobStage') return
  if (['recorded', 'transcribed', 'jobFailed'].includes(event.event)) {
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
    case 'recordStart': case 'recordStop': return record(method === 'recordStart')
    case 'summarySettings': return summaries.settings()
    case 'saveSummaryAgent': return summaries.save(fields)
    case 'summaryDefault': return summaries.setDefault(fields)
    case 'summarize': return summaries.summarize(fields, false)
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
    if (method !== 'snapshot') {
      const resultId = method === 'importMedia' ? (result as { id?: string })?.id : undefined
      diagnostics.write('system', method, { job: jobId(parameters?.id ?? resultId),
        durationMs: Date.now() - started })
    }
    return result
  } catch (cause) {
    if (method !== 'snapshot') diagnostics.write('system', method, {
      job: jobId(parameters?.id), errorType: (cause as Error).name,
      message: ['authorize', 'obsTest'].includes(method) && cause instanceof Error
        ? safeError(cause.message) : undefined,
    }, 'error')
    throw cause
  }
}

async function currentSnapshot() {
  const result = await engine.call<Snapshot>('snapshot')
  const own = capture.active?.started
  result.recording = {
    active: Boolean(own || result.obs.recording),
    started: own || result.obs.started,
    backend: own ? 'native' : result.obs.recording ? 'obs' : result.settings.capture_backend ?? 'native',
  }
  return result
}

async function record(start: boolean) {
  if (recordingCommand) return
  recordingCommand = true
  try {
    if (!start && capture.active) {
      const outcome = await capture.stop()
      if (outcome?.id) await engine.call('nativeFinished', { id: outcome.id })
      if (outcome?.problem) throw outcome.problem
      return
    }
    const fresh = await currentSnapshot()
    if (start && !fresh.recording?.active && fresh.recording?.backend === 'native') {
      showMain()
      if (!main) throw new Error('Open the main window to start recording.')
      const mode = fresh.settings.capture_mode ?? 'screen'
      await capture.start(main.webContents, fresh.paths.recordings, mode,
                          mode === 'screen' && process.platform === 'win32')
    } else if (!start && fresh.obs.recording) {
      await engine.call('obsStop')
    } else if (start && !fresh.recording?.active) {
      await engine.call('obsStart')
    }
  } finally {
    recordingCommand = false
    void refreshTray()
  }
}

protocol.registerSchemesAsPrivileged([
  { scheme: 'studio-media', privileges: { standard: true, secure: true, stream: true } },
])

function createWindow(view = 'workspace') {
  const compact = view === 'tray'
  const window = new BrowserWindow({
    width: compact ? 312 : 1380,
    height: compact ? 193 : 875,
    minWidth: compact ? 312 : 820,
    minHeight: compact ? 193 : 565,
    frame: !compact,
    alwaysOnTop: compact,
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
  if (process.env.ELECTRON_RENDERER_URL) {
    const url = new URL(process.env.ELECTRON_RENDERER_URL)
    url.searchParams.set('view', view)
    void window.loadURL(url.href)
  } else {
    void window.loadFile(join(__dirname, '../renderer/index.html'), { query: { view } })
  }
  return window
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
    main.on('closed', () => { main = undefined })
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
    snapshot = await currentSnapshot()
    const recording = Boolean(snapshot.recording?.active)
    const next = `${snapshot.obs.connected}/${recording}/${snapshot.settings.locale}/${snapshot.recording?.backend}`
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
    closeMcp?.()
    engine.close()
  })
  void app.whenReady().then(() => {
    diagnostics.write('system', 'app.started', { version: app.getVersion() })
    session.defaultSession.setPermissionRequestHandler((contents, permission, callback, details) => {
      const recording = capture.active?.owner === contents
      const clipboardWrite = permission === 'clipboard-sanitized-write'
        && (contents === main?.webContents || contents === panel?.webContents)
      callback(Boolean(clipboardWrite || (recording && (permission === 'display-capture'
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
    ipcMain.handle('studio:choose', async (event, kind: FileKind) => {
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
        : { properties: ['openFile'], filters: filters[kind] }
      const owner = BrowserWindow.fromWebContents(event.sender)
      const result = owner ? await dialog.showOpenDialog(owner, options)
        : await dialog.showOpenDialog(options)
      diagnostics.write('ui', 'dialog.result', { kind, cancelled: result.canceled })
      return result.canceled ? null : result.filePaths[0]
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
    ipcMain.handle('studio:reveal', async (event, id: string, kind: 'source' | 'result') => {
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
        const audio = await engine.call<string | null>('media', {
          id: url.hostname, preview: url.pathname === '/preview',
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
      if (method === 'summarize') return summaries.summarize(values, true)
      if (method === 'summaryOptions') {
        const { agents, prompts, default_agent, default_prompt } = await summaries.settings()
        return { agents: agents.map(({ id, name, kind, model, reasoning, detected }) => ({
          id, name, kind, model, reasoning, detected,
        })), prompts: prompts.map(({ id, name }) => ({ id, name })), default_agent, default_prompt }
      }
      if (method === 'getSummary' || method === 'setSummary') return engine.call(method, values)
      await userCommand('recordStart')
      const info = (await currentSnapshot()).recording
      if (!info?.active) throw new Error('Recording did not start. Check studio-mtng recording settings.')
      return info
    }).then((close) => { if (quitting) close(); else closeMcp = close })
      .catch(() => diagnostics.write('system', 'mcp.control.unavailable', {}, 'error'))
    void refreshTray()
    setInterval(() => { void refreshTray() }, 2200).unref()
  })
}
