import { join } from 'node:path'
import { app, Menu, nativeImage, Tray } from 'electron'
import { wordsFor } from '../shared/i18n'
import type { DesktopHost } from './desktopHost'
import { safeError } from './diagnostics'
import type { Dictation } from './dictation'
import type { Recording } from './recording'

export function createTray(host: DesktopHost, voice: Dictation, controls: Recording) {
  const { engine, diagnostics } = host
  const { capture, callRecording, recordingSession, currentSnapshot, record, updateRecordingMetadata, widget } = controls
  let tray: Tray | undefined
  let trayState = ''
  let refreshing = false
  let refreshPending = false
  const presentedCalls = new Set<string>()
  let browserCapture = ''
  const icon = join(app.getAppPath(), 'resources', 'icon.png')
  const liveIcon = join(app.getAppPath(), 'resources', 'icon-recording.png')

  function initialize() {
    tray = new Tray(nativeImage.createFromPath(icon).resize({ width: 18, height: 18 }))
    tray.on('click', () => {
      if (capture.active?.started || host.snapshot?.recording?.active) widget.show(true)
      else host.showMain()
    })
    tray.setToolTip('studio-mtng')
  }

  async function refreshTray() {
    if (host.quitting) return
    if (refreshing) { refreshPending = true; return }
    refreshing = true
    try {
      host.snapshot = await currentSnapshot(true)
      voice.warm(host.snapshot)
      if (host.snapshot.settings.dictation_widget && !voice.window) voice.show(false)
      if (!host.closing && !recordingSession.command && !voice.active && !host.pcmProbe) {
        const action = callRecording.action(host.snapshot)
        if (action) {
          try {
            if ('stop' in action) {
              diagnostics.write('system', 'recording.autostop', { job: action.stop })
              await record(false, {}, undefined, action.stop)
            }
            else if ('link' in action) {
              const metadata = await engine.call<Record<string, unknown>>('detectedRecording', action.link)
              const current = capture.active?.metadata ?? host.snapshot.recording?.metadata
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
            host.main?.webContents.send('studio:event', { event: 'failure', data: { message: (error as Error).message } })
          }
          host.snapshot = await currentSnapshot(true)
        }
      }
      const recording = host.snapshot.recording
      widget.sync(recording)
      const active = Boolean(recording?.active)
      const chromeCapture = active ? 'active:' + (recording?.call ?? '') : ''
      if (chromeCapture !== browserCapture) {
        await engine.call('browserCapture', { active, id: recording?.call ?? '' })
        browserCapture = chromeCapture
      }
      const calls = host.snapshot.calls ?? []
      for (const id of presentedCalls) {
        if (calls.some((call) => call.id === id && call.state !== 'ended')) continue
        presentedCalls.delete(id)
      }
      const offers = active || host.closing ? [] : calls.filter((call) => call.offer && call.state === 'active'
        && !callRecording.hasRecording(call.id))
      const prompts = offers.length === 1 && typeof offers[0].auto_event === 'string' ? [] : offers
      if (prompts.some((call) => !presentedCalls.has(call.id))) {
        for (const call of prompts) presentedCalls.add(call.id)
        host.showMain()
      }
      const words = wordsFor(host.snapshot.settings.locale)
      const offer = prompts.length > 0
      const title = typeof recording?.metadata?.title === 'string' ? recording.metadata.title : ''
      const next = JSON.stringify([host.snapshot.obs.connected, active, recording?.id, host.snapshot.settings.locale,
        recording?.backend, recording?.mode, title, offer])
      if (next === trayState) return
      trayState = next
      diagnostics.write('system', 'obs.state', { connected: host.snapshot.obs.connected, recording: active })
      const source = recording?.backend === 'obs' ? 'OBS' : recording?.mode === 'microphone'
        ? words.captureMicrophone : recording?.loopback ? words.captureWindowsLoopback : words.captureScreen
      tray?.setImage(nativeImage.createFromPath(active ? liveIcon : icon).resize({ width: 18, height: 18 }))
      tray?.setToolTip(active ? [words.recording, title, source].filter(Boolean).join(' · ') : 'studio-mtng')
      tray?.setContextMenu(Menu.buildFromTemplate([
        { label: active ? ['● ' + words.recording, title].filter(Boolean).join(' · ') : words.meetingRecordingIdle, enabled: false },
        { label: words.openMeetingPanel, click: () => widget.show(true) },
        { label: active ? words.stopRecording : words.startRecording, click: () => {
          const method = active ? 'recordStop' : 'recordStart'
          diagnostics.write('ui', 'tray.' + method)
          void host.userCommand(method, active ? { id: recording?.id } : undefined)
            .then(refreshTray).catch((error: Error) => {
              host.showMain()
              host.main?.webContents.send('studio:event', { event: 'failure', data: { message: error.message } })
            })
        } },
        ...(offer ? [{ label: words.callStarted, click: host.showMain }] : []),
        { type: 'separator' },
        { label: words.openStudio, click: host.showMain },
        { label: words.openDictation, click: () => voice.show(false) },
        { label: words.quit, click: () => { diagnostics.write('ui', 'tray.quit'); app.quit() } },
      ]))
    } catch {
      // The workspace reports launch errors and retries on its next refresh.
    } finally {
      refreshing = false
      if (refreshPending) { refreshPending = false; void refreshTray() }
    }
  }

  return { initialize, refresh: refreshTray }
}
