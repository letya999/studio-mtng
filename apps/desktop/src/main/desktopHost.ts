import { writeFile } from 'node:fs/promises'
import { join } from 'node:path'
import { app, type BrowserWindow, dialog } from 'electron'
import type { Snapshot, StudioEvent } from '../shared/contracts'
import type { Diagnostics } from './diagnostics'
import type { Engine } from './engine'

export interface DesktopHost {
  readonly engine: Engine
  readonly diagnostics: Diagnostics
  readonly main?: BrowserWindow
  readonly quitting: boolean
  readonly closing: boolean
  pcmProbe?: 'permission' | 'active'
  snapshot?: Snapshot
  createWindow(view: 'dictation' | 'meeting', start?: boolean): BrowserWindow
  showMain(): void
  sendToMain(event: StudioEvent): void
  userCommand(method: string, parameters?: Record<string, unknown>): Promise<unknown>
  refreshTray(): Promise<void>
}

export async function saveMarkdownFile(filename: string, body: string, parent?: BrowserWindow) {
  const options = { defaultPath: filename, filters: [{ name: 'Markdown', extensions: ['md'] }] }
  const result = parent ? await dialog.showSaveDialog(parent, options) : await dialog.showSaveDialog(options)
  if (!result.canceled && result.filePath) await writeFile(result.filePath, body, 'utf8')
}

export const extensionPath = () => join(app.isPackaged ? process.resourcesPath : join(app.getAppPath(), 'resources'), 'meet-extension')
export const jobId = (value: unknown) => typeof value === 'string' && /^[a-f0-9]{32}$/.test(value)
  ? value : undefined
