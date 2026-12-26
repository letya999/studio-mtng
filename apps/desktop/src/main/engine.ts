import { spawn } from 'node:child_process'
import type { ChildProcessWithoutNullStreams } from 'node:child_process'
import { createInterface } from 'node:readline'
import { delimiter, dirname, join, resolve } from 'node:path'
import { app } from 'electron'
import { engineErrorType, type Diagnostics } from './diagnostics'
import type { StudioEvent } from '../shared/contracts'

export const repo = resolve(app.getAppPath(), '../..')
export const data = process.env.STUDIO_MTNG_DATA ?? (
  !app.isPackaged ? join(repo, 'data') :
    process.platform === 'win32' && process.env.LOCALAPPDATA
      ? join(process.env.LOCALAPPDATA, 'studio-mtng', 'data')
      : join(app.getPath('userData'), 'data')
)

const binary = process.platform === 'win32' ? 'studio-mtng-engine.exe' : 'studio-mtng-engine'
const engineDir = join(process.resourcesPath, 'runtime', 'studio-mtng-engine')
const macToolPaths = app.isPackaged && process.platform === 'darwin'
  ? ['/opt/homebrew/bin', '/usr/local/bin']
  : []
export const command = app.isPackaged ? join(engineDir, binary) : 'uv'
export const args = [
  ...(app.isPackaged ? [] : [
    'run', '--project', repo, '--extra', 'desktop', '--extra', 'diarization', 'studio-mtng-worker',
  ]),
  '--data', data,
]

type Pending = {
  resolve: (value: unknown) => void
  reject: (reason: Error) => void
  deadline: ReturnType<typeof setTimeout>
}

export class Engine {
  private process?: ChildProcessWithoutNullStreams
  private readonly pending = new Map<number, Pending>()
  private next = 0

  constructor(private readonly diagnostics: Diagnostics,
              private readonly emit: (event: StudioEvent) => void,
              private readonly onDisconnect: (error: Error) => void,
              private readonly mode?: '--dictation-worker' | '--shortcut-worker') {}

  private start() {
    const bundled = join(process.resourcesPath, 'runtime', 'tools')
    const child = spawn(command, this.mode ? [...args, this.mode] : args, {
      cwd: app.isPackaged ? dirname(command) : repo,
      env: {
        ...process.env,
        PATH: [app.isPackaged ? bundled : '', process.env.PATH, ...macToolPaths]
          .filter(Boolean).join(delimiter),
        PYTHONIOENCODING: 'utf-8',
      },
      windowsHide: true,
      // Windows ends attached children with the app, but this engine finishes the queue after it.
      detached: app.isPackaged && process.platform === 'win32' && !this.mode,
    })
    this.process = child
    const lines = createInterface({ input: child.stdout })
    lines.on('line', (line) => {
      let message
      try { message = JSON.parse(line) } catch { return }
      if (message.event) {
        this.emit(message)
        return
      }
      const pending = this.pending.get(message.id)
      if (!pending) return
      clearTimeout(pending.deadline)
      this.pending.delete(message.id)
      if (message.error) pending.reject(new Error(message.error))
      else pending.resolve(message.result)
    })
    if (!app.isPackaged) child.stderr.on('data', (bytes) => process.stderr.write(bytes))
    const worker = this.mode ?? 'main'
    createInterface({ input: child.stderr }).on('line', (line) => {
      const errorType = engineErrorType(line)
      if (errorType) this.diagnostics.write('system', 'engine.stderr', { worker, errorType }, 'error')
    })
    const disconnected = (error: Error) => {
      if (this.process !== child) return
      this.process = undefined
      this.onDisconnect(error)
      this.pending.forEach(({ reject, deadline }) => {
        clearTimeout(deadline)
        reject(error)
      })
      this.pending.clear()
    }
    child.on('error', disconnected)
    child.on('close', (code, signal) => {
      if (code !== 0) this.diagnostics.write('system', 'engine.exit', { worker, code: code ?? undefined, signal: signal ?? undefined }, 'error')
      disconnected(new Error('The local transcription engine stopped.'))
    })
    child.stdin.on('error', disconnected)
    return child
  }

  call<T>(method: string, args: Record<string, unknown> = {}): Promise<T> {
    return new Promise((resolve, reject) => {
      const child = this.process ?? this.start()
      const id = ++this.next
      const deadline = setTimeout(() => {
        this.pending.delete(id)
        reject(new Error('The local engine did not respond.'))
      }, 180_000)
      this.pending.set(id, { resolve: (value) => resolve(value as T), reject, deadline })
      child.stdin.write(JSON.stringify({ id, method, args }) + '\n')
    })
  }

  close() {
    const child = this.process
    if (!child) return
    child.stdin.end()
    child.unref()
    for (const stream of [child.stdin, child.stdout, child.stderr]) {
      (stream as unknown as { unref?: () => void }).unref?.()
    }
  }
}
