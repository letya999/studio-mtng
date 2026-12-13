import { contextBridge, ipcRenderer } from 'electron'
import type { Desktop, StudioEvent } from '../shared/contracts'

const studio: Desktop = {
  call: (method, args) => ipcRenderer.invoke('studio:call', method, args),
  choose: (kind) => ipcRenderer.invoke('studio:choose', kind),
  chooseMany: (kind) => ipcRenderer.invoke('studio:choose', kind, true),
  openLink: (url) => ipcRenderer.invoke('studio:open', url),
  openMeetingFile: (id) => ipcRenderer.invoke('studio:meeting-file', id),
  removeTranscript: (id) => ipcRenderer.invoke('studio:remove-transcript', id),
  deleteTask: (id) => ipcRenderer.invoke('studio:delete-task', id),
  reveal: (id, kind) => ipcRenderer.invoke('studio:reveal', id, kind),
  mcp: () => ipcRenderer.invoke('studio:mcp'),
  extension: (action) => ipcRenderer.invoke('studio:extension', action),
  showMain: () => ipcRenderer.invoke('studio:show'),
  logUi: (action, control) => ipcRenderer.send('studio:ui-log', action, control),
  logs: () => ipcRenderer.invoke('studio:logs'),
  captureChunk: (bytes) => ipcRenderer.invoke('studio:capture-chunk', bytes),
  captureLive: (track, pcm, offset) => ipcRenderer.invoke('studio:capture-live', track, pcm, offset),
  captureEnded: (reason, continuing) => ipcRenderer.send('studio:capture-ended', reason, continuing),
  pcmProbe: (start) => ipcRenderer.invoke('studio:pcm-probe', start),
  dictation: (command, value) => ipcRenderer.invoke('studio:dictation', command, value),
  meetingWidget: (command) => ipcRenderer.invoke('studio:meeting-widget', command),
  onEvent: (callback) => {
    const listener = (_event: Electron.IpcRendererEvent, data: StudioEvent) => callback(data)
    ipcRenderer.on('studio:event', listener)
    return () => ipcRenderer.removeListener('studio:event', listener)
  },
}

contextBridge.exposeInMainWorld('studio', studio)
