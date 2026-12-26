import { join } from 'node:path'
import { type BrowserWindow, clipboard, globalShortcut, screen } from 'electron'
import type { DictationCommand, DictationSize, Snapshot } from '../shared/contracts'
import { wordsFor } from '../shared/i18n'
import type { DesktopHost } from './desktopHost'
import { safeError } from './diagnostics'
import { DictationTrace, type TracedDictationUpdate } from './dictationTrace'
import { dictationAccelerator } from './dictationShortcut'
import { data, Engine } from './engine'
import { compactWidgetSize, placeWidget, trackWidgetPointer } from './floatingWindow'

export function createDictation(host: DesktopHost, currentSnapshot: (light?: boolean) => Promise<Snapshot>,
                                recordingBusy: () => boolean) {
  const { engine, diagnostics } = host
  let dictation: BrowserWindow | undefined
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
  const dictationEngine = new Engine(diagnostics, () => {}, () => { warmedDictationModel = undefined }, '--dictation-worker')
  const shortcutEngine = new Engine(diagnostics, () => {}, () => {}, '--shortcut-worker')
  const dictationTrace = new DictationTrace(join(data, 'logs'))
  const dictationSizes = {
    button: compactWidgetSize,
    medium: { width: 280, height: 101 },
    large: { width: 420, height: 236 },
  } satisfies Record<DictationSize, { width: number; height: number }>

  function initialize() {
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
  }

  async function preferences(fields: Record<string, unknown>) {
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
        throw new Error(wordsFor(host.snapshot?.settings.locale).dictationShortcutConflict)
      }
      changingHotkey = true
    }
    let result: unknown
    try {
      result = await engine.call('preferences', fields)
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
    return { result, values }
  }

  function settleDictationSession(token: symbol, event: 'session.finish' | 'session.cancel') {
    if (dictationSession !== token) return
    dictationTrace.end(token, event)
    dictationSession = undefined
    dictationStart = undefined
    if (host.quitting) return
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
    if (host.closing) return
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
    const words = wordsFor(host.snapshot?.settings.locale)
    const accelerator = dictationAccelerator(key, hold, process.platform)
    if (!accelerator) throw new Error(hold ? words.dictationHoldFunctionKey : words.dictationShortcutInvalid)
    return accelerator
  }

  function registerDictationHotkey(key: string) {
    try {
      return globalShortcut.register(key, () => {
        if (host.closing || key !== dictationHotkey) return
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
    if (host.closing) return
    if (dictation) {
      if (!dictation.isVisible() && !dictation.webContents.isLoading()) dictation.showInactive()
      return
    }
    const widget = host.createWindow('dictation', start)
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
        event: 'themeChanged', data: { theme: host.snapshot?.settings.theme ?? 'system' },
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

  function armDictation() {
    if (host.closing || host.pcmProbe || recordingBusy() || dictationSession || host.snapshot?.recording?.active) {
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
        try { preferences = { ...(host.snapshot ?? await currentSnapshot(true)).settings } }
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
        host.showMain()
        const event = { event: 'dictationSettings', data: {} }
        host.sendToMain(event)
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
        host.showMain()
        const event = { event: 'dictationModels', data: {} }
        host.sendToMain(event)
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

  function close() {
    dictationTrace.setEnabled(false)
    globalShortcut.unregisterAll()
    dictationEngine.close()
    shortcutEngine.close()
  }

  return {
    initialize, preferences, close,
    command: dictationCommand, show: showDictation, warm: warmDictationModel,
    selectModel: selectedDictationModel, engine: dictationEngine, trace: dictationTrace,
    get window() { return dictation },
    get active() { return Boolean(dictationSession) },
  }
}

export type Dictation = ReturnType<typeof createDictation>
