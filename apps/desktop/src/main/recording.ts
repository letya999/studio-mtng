import type { MeetingPanel, Snapshot } from '../shared/contracts'
import { wordsFor } from '../shared/i18n'
import { CallRecording, type CallStart } from './callRecording'
import type { DesktopHost } from './desktopHost'
import type { Dictation } from './dictation'
import { LiveMeeting } from './liveMeeting'
import { createMeetingWidget } from './meetingWidget'
import { NativeCapture } from './nativeCapture'

export function createRecording(host: DesktopHost, voice: Dictation, extensionPath: () => string) {
  const { engine, diagnostics } = host
  const recordingSession: {
    command?: { start: boolean; expected?: string; result: ReturnType<typeof recordingStatus> }
    pause?: Promise<void>
    notice: string
    live?: LiveMeeting
  } = { notice: '' }
  const capture = new NativeCapture()
  const callRecording = new CallRecording()
  const widget = createMeetingWidget(host, { capture, callRecording, recordingSession, recordingStatus })

  async function currentSnapshot(light = false) {
    const result = await engine.call<Snapshot>(light ? 'liveSnapshot' : 'snapshot')
    result.extension_path = extensionPath()
    result.dictation_trace = voice.trace.enabled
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
    result.meeting_widget_available = Boolean(widget.recording?.id || (result.recording.active && result.recording.id))
    if (owner && owner.capture === result.recording.id) {
      result.recording.call = owner.call
      result.recording.client = owner.client
    }
    if (result.recording.active && result.recording.id) {
      result.recording.panel = await engine.call<MeetingPanel>('meetingPanel', {
        id: result.recording.id, event: result.recording.metadata?.event_key ?? '',
      })
    }
    if (own) result.recording.live = recordingSession.live?.snapshot(capture.elapsed()) ?? {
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

  async function record(start: boolean, fields: Record<string, unknown> = {}, detected?: CallStart, expected?: string) {
    if (start && host.closing) throw new Error('Studio Meeting is closing.')
    if (start && (host.pcmProbe || voice.active)) throw new Error('Stop dictation or the microphone test before recording.')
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
      void host.refreshTray()
    }
  }

  async function changeRecording(start: boolean, fields: Record<string, unknown>, detected?: CallStart, expected?: string) {
    await recordingSession.pause?.catch(() => {})
    if (!start && capture.active) {
      if (expected && capture.active.id !== expected) return recordingStatus()
      const widgetRecording = widget.recording
      if (widgetRecording?.id === capture.active.id) {
        widgetRecording.elapsed = capture.elapsed()
        if (recordingSession.live) widgetRecording.live = recordingSession.live.snapshot(widgetRecording.elapsed)
      }
      recordingSession.live?.stop()
      recordingSession.live = undefined
      const outcome = await capture.stop()
      if (outcome?.id) await engine.call('nativeFinished', { id: outcome.id })
      if (outcome?.problem) throw outcome.problem
      const status = await recordingStatus(outcome?.id ?? '')
      widget.sync(status)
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
      if (!host.main || (detected?.automatic && mode === 'screen' && !host.main.isFocused())) host.showMain()
      if (!host.main) throw new Error('Open the main window to start recording.')
      const model = voice.selectModel(fresh)
      const remote = fresh.settings.processing?.live === true
      if (fresh.settings.meeting_live !== false && (remote || (model?.ready && !model.downloading))) {
        const modelId = remote ? 'server' : model!.id
        recordingSession.live = new LiveMeeting(remote ? engine : voice.engine, modelId, (event, value) => {
          diagnostics.write('system', 'meeting.live.' + event, { durationMs: value, model: modelId })
        }, remote)
      }
      try {
        await capture.start(host.main.webContents, fresh.paths.recordings, mode, mode === 'screen' && process.platform === 'win32',
          metadata, fresh.settings.audio_input, Boolean(recordingSession.live))
        const active = capture.active
        if (active?.started) widget.sync({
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
    widget.sync(status, Boolean(detected), fresh.settings.meeting_panel_auto ?? true)
    if (detected && status.active && status.id) {
      const client = fresh.calls?.find((call) => call.id === detected.id)?.client ?? ''
      callRecording.started(detected.id, status.id, client, detected.automatic, detected.automatic && !metadata.event_key)
      diagnostics.write('system', 'callRecording.started', {
        client, automatic: detected.automatic, linked: Boolean(metadata.event_key),
      })
    }
    if (start && status.active) {
      const event = { event: 'recordingStarted', data: { id: status.id } }
      host.sendToMain(event)
    }
    return status
  }

  function stopCapture(reason: string, continuing = false) {
    const active = capture.active
    if (!active || recordingSession.command?.start === false) return
    diagnostics.write('system', 'recording.inputEnded', { reason, continuing, job: active.id }, 'error')
    const words = wordsFor(host.snapshot?.settings.locale)
    recordingSession.notice = continuing ? words.recordingInputLost : words.recordingInterrupted
    if (continuing) return
    void host.userCommand('recordStop', { id: active.id }).catch((error: Error) => {
      host.main?.webContents.send('studio:event', { event: 'failure', data: { message: error.message } })
    })
  }

  return {
    capture, callRecording, recordingSession, widget,
    currentSnapshot, recordingStatus, record, updateRecordingMetadata, stopCapture,
  }
}

export type Recording = ReturnType<typeof createRecording>
