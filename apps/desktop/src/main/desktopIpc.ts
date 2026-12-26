import { BrowserWindow, clipboard, desktopCapturer, dialog, ipcMain, protocol, screen, session, shell } from 'electron'
import type { DictationCommand, FileKind, LiveTrack, MeetingWidgetCommand } from '../shared/contracts'
import { type DesktopHost, extensionPath, jobId } from './desktopHost'
import type { Dictation } from './dictation'
import { args, command } from './engine'
import { wavResponse } from './media'
import { mediaExtensions } from './mediaLaunch'
import { openLink } from './openLink'
import type { Recording } from './recording'

const methods = new Set([
  'configureProcessing', 'processHere', 'archive', 'exportArchive',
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

export function registerDesktopIpc(host: DesktopHost, voice: Dictation, controls: Recording) {
  const { engine, diagnostics } = host
  const { widget, capture, recordingSession, stopCapture } = controls

  function trusted(event: Electron.IpcMainInvokeEvent | Electron.IpcMainEvent) {
    if (event.sender !== host.main?.webContents) {
      throw new Error('Unknown studio-mtng window')
    }
  }

  session.defaultSession.setPermissionRequestHandler((contents, permission, callback, details) => {
    const recording = capture.active?.owner === contents
    const microphone = details.isMainFrame && permission === 'media' && 'mediaTypes' in details
      && details.mediaTypes?.length === 1 && details.mediaTypes[0] === 'audio'
    const probe = microphone && host.pcmProbe === 'permission' && contents === host.main?.webContents
    const voiceCapture = microphone && voice.active && contents === voice.window?.webContents
    if (probe) host.pcmProbe = 'active'
    const clipboardWrite = permission === 'clipboard-sanitized-write'
      && contents === host.main?.webContents
    callback(Boolean(voiceCapture || probe || clipboardWrite || (recording && (permission === 'display-capture'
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
    if (event.sender !== host.main?.webContents || event.senderFrame !== event.sender.mainFrame
        || typeof start !== 'boolean') throw new Error('Invalid microphone test request.')
    if (start && (host.pcmProbe || voice.active || capture.active || recordingSession.command || host.snapshot?.recording?.active)) {
      throw new Error('Stop the current recording or microphone test before starting another.')
    }
    host.pcmProbe = start ? 'permission' : undefined
  })
  ipcMain.handle('studio:dictation', (event, action: DictationCommand, value: unknown) => {
    if (event.senderFrame !== event.sender.mainFrame) throw new Error('Invalid dictation window.')
    if (action === 'open') {
      trusted(event)
      voice.show(false)
      return
    }
    if (event.sender !== voice.window?.webContents) throw new Error('Invalid dictation window.')
    return voice.command(action, value)
  })
  ipcMain.handle('studio:meeting-widget', (event, command: MeetingWidgetCommand) => {
    if (event.senderFrame !== event.sender.mainFrame || !command || typeof command !== 'object') {
      throw new Error('Invalid meeting widget request.')
    }
    if (command.action === 'open') {
      trusted(event)
      widget.show(true)
      return
    }
    if (event.sender !== widget.window?.webContents) throw new Error('Invalid meeting widget window.')
    return widget.command(command)
  })
  ipcMain.on('studio:ui-log', (event, action: unknown, control: unknown) => {
    if (event.sender !== host.main?.webContents) return
    if (typeof action === 'string' && ['click', 'change', 'submit', 'cancel'].includes(action)
      && typeof control === 'string' && /^[a-zA-Z0-9_.:-]{1,140}$/.test(control)) {
      diagnostics.write('ui', action, { control })
    }
  })
  ipcMain.handle('studio:logs', (event) => { trusted(event); return diagnostics.recent() })
  ipcMain.handle('studio:call', (event, method: string, args?: Record<string, unknown>) => {
    trusted(event)
    if (!methods.has(method)) throw new Error('Unknown desktop command')
    return host.userCommand(method, args)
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
    if (event.sender !== widget.window?.webContents || event.senderFrame !== event.sender.mainFrame) trusted(event)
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
    const staged = await host.userCommand('removeTranscript', { id }) as string | null
    if (staged) {
      try { await shell.trashItem(staged) }
      catch { diagnostics.write('system', 'transcript.trash.pending', { job: jobId(id) }, 'error') }
    }
  })
  ipcMain.handle('studio:delete-task', async (event, id: string) => {
    trusted(event)
    await host.userCommand('deleteTask', { id })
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
  ipcMain.handle('studio:show', (event) => { trusted(event); host.showMain() })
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
}
