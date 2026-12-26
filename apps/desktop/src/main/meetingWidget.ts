import { type BrowserWindow, screen } from 'electron'
import type { MeetingPanel, MeetingWidgetCommand, MeetingWidgetState, Snapshot } from '../shared/contracts'
import { wordsFor } from '../shared/i18n'
import type { CallRecording } from './callRecording'
import { type DesktopHost, saveMarkdownFile } from './desktopHost'
import { compactWidgetSize, placeWidget, resizedWidget, trackWidgetPointer } from './floatingWindow'
import type { LiveMeeting } from './liveMeeting'
import type { NativeCapture } from './nativeCapture'

interface RecordingControls {
  capture: NativeCapture
  callRecording: CallRecording
  recordingSession: { command?: object; pause?: Promise<void>; notice: string; live?: LiveMeeting }
  recordingStatus(): Promise<Snapshot['recording'] | { active: false }>
}

export function createMeetingWidget(host: DesktopHost, controls: RecordingControls) {
  const { engine, diagnostics } = host
  const { capture, callRecording, recordingSession, recordingStatus } = controls
  let meetingWidget: BrowserWindow | undefined
  let widgetRecording: Snapshot['recording']
  let widgetExpanded = false
  let widgetHidden = false
  let widgetEndTime = 0
  let widgetSize = { width: 950, height: 496 }
  let widgetPosition: Electron.Point | undefined
  let finishWidgetGesture: ((apply: boolean) => void) | undefined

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
    if (host.closing) return
    widgetHidden = false
    if (meetingWidget) {
      if (expand && !widgetExpanded) resizeMeetingWidget(true)
      if (!meetingWidget.webContents.isLoading()) {
        if (expand) meetingWidget.show()
        else meetingWidget.showInactive()
      }
      return
    }
    const window = meetingWidget = host.createWindow('meeting')
    if (process.platform === 'win32') window.setAlwaysOnTop(true, 'screen-saver')
    updateMeetingProtection(host.snapshot?.settings.meeting_panel_protected ?? false)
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
                             auto = host.snapshot?.settings.meeting_panel_auto) {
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
    if (!host.closing && expand && (!widgetExpanded || !meetingWidget?.isVisible())) showMeetingWidget(true)
    else if (next && !host.closing && !meetingWidget?.isVisible()) {
      if (meetingWidget && widgetExpanded) resizeMeetingWidget(false)
      showMeetingWidget()
    }
  }

  function meetingWidgetState(): MeetingWidgetState {
    const recording = widgetRecording
    const windowState = { visible: meetingWidget?.isVisible() ?? false, expanded: widgetExpanded }
    if (!recording?.id) return { ...windowState, id: '', title: '', source: '', active: false, elapsed: 0 }
    const own = capture.active?.id === recording.id
    const elapsed = recording.active ? (own ? capture.elapsed()
      : recording.elapsed ?? Math.max(0, (Date.now() - Date.parse(recording.started)) / 1000)) : widgetEndTime
    const words = wordsFor(host.snapshot?.settings.locale)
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
        if (!state.active) await host.userCommand('recordStart')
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
        if (id && command.id === id && state.active) await host.userCommand('recordStop', { id })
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
          throw new Error(wordsFor(host.snapshot?.settings.locale).meetingAgendaSaveError)
        }
        return engine.call('meetingAnnotation', { id, event, action: 'document', offset: state.elapsed, markdown: command.markdown })
      case 'annotate': {
        if (command.id !== id || !state.active || !['agenda', 'next', 'mark', 'note'].includes(command.kind)) {
          throw new Error(wordsFor(host.snapshot?.settings.locale).meetingRecordingEnded)
        }
        const { text, agenda, save_series } = command.fields ?? {}
        return engine.call('meetingAnnotation', { id, event, action: command.kind, offset: state.elapsed, text, agenda, save_series })
      }
      case 'download': {
        if (!id || command.id !== id) throw new Error(wordsFor(host.snapshot?.settings.locale).meetingAgendaDownloadError)
        const panel = await engine.call<MeetingPanel>('meetingPanel', { id, event })
        if (panel.markdown !== undefined) return saveMarkdownFile('agenda.md', panel.markdown, window)
        return
      }
    }
  }

  return {
    show: showMeetingWidget, sync: syncMeetingWidget, protect: updateMeetingProtection, command: meetingWidgetCommand,
    get window() { return meetingWidget },
    get recording() { return widgetRecording },
  }
}
