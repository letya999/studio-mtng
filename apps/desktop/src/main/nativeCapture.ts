import { randomUUID } from 'node:crypto'
import { mkdir, open, rename, writeFile, type FileHandle } from 'node:fs/promises'
import { join } from 'node:path'
import type { WebContents } from 'electron'
import type { CaptureMode } from '../shared/contracts'

type Capture = {
  id: string
  folder: string
  file: FileHandle
  owner: WebContents
  mode: CaptureMode
  started: string
  clock: number
  pausedAt?: number
  bytes: number
  metadata: Record<string, unknown>
  writing?: Promise<void>
  writeMetadata?: Promise<void>
}

export class NativeCapture {
  private current?: Capture

  get active() { return this.current }

  async start(
    owner: WebContents, directory: string, mode: CaptureMode, loopback: boolean,
    metadata: Record<string, unknown> = {}, input = '', live = false,
  ) {
    if (this.current) return
    const id = randomUUID().replaceAll('-', '')
    const folder = join(directory, id)
    const started = new Date().toISOString()
    await mkdir(folder, { recursive: true })
    await writeFile(join(folder, 'capture.json'), JSON.stringify({ started, mode, metadata }), { flag: 'wx' })
    const file = await open(join(folder, 'source.webm.part'), 'wx')
    const capture: Capture = { id, folder, file, owner, mode, started: '', clock: 0, bytes: 0, metadata }
    this.current = capture
    try {
      const startedAt: number = await owner.executeJavaScript(
        `window.studioRecorder.start(${JSON.stringify(mode)}, ${loopback}, ${JSON.stringify(input)}, ${live})`, true,
      )
      capture.clock = performance.now() - Math.max(0, Date.now() - startedAt)
      capture.started = new Date(startedAt).toISOString()
      await this.updateMetadata({})
    } catch (error) {
      await this.stop().catch(() => {})
      throw error
    }
  }

  async append(owner: WebContents, bytes: Uint8Array) {
    const capture = this.current
    if (!capture || capture.owner !== owner || !(bytes instanceof Uint8Array)
      || !bytes.byteLength || bytes.byteLength > 64 * 1024 * 1024) {
      throw new Error('No matching recording is open for this audio or video chunk.')
    }
    capture.writing = (capture.writing ?? Promise.resolve()).then(async () => {
      await capture.file.writeFile(bytes)
      capture.bytes += bytes.byteLength
    })
    await capture.writing
  }

  async updateMetadata(metadata: Record<string, unknown>) {
    const capture = this.current
    if (!capture) return false
    capture.metadata = { ...capture.metadata, ...metadata }
    const file = join(capture.folder, 'capture.json')
    const temporary = join(capture.folder, 'capture.json.next')
    const data = JSON.stringify({
      started: capture.started || new Date().toISOString(), mode: capture.mode, metadata: capture.metadata,
    })
    capture.writeMetadata = (capture.writeMetadata ?? Promise.resolve()).catch(() => {}).then(async () => {
      await writeFile(temporary, data)
      await rename(temporary, file)
    })
    await capture.writeMetadata
    return true
  }

  async pause(paused: boolean) {
    const capture = this.current
    if (!capture?.started || paused === (capture.pausedAt !== undefined)) return
    const now = performance.now()
    await capture.owner.executeJavaScript(`window.studioRecorder.pause(${paused})`)
    if (paused) capture.pausedAt = now
    else if (capture.pausedAt !== undefined) {
      capture.clock += now - capture.pausedAt
      capture.pausedAt = undefined
    }
  }

  elapsed() {
    const capture = this.current
    return capture?.started ? Math.max(0, ((capture.pausedAt ?? performance.now()) - capture.clock) / 1000) : 0
  }

  async stop() {
    const capture = this.current
    if (!capture) return
    let problem: unknown
    try {
      if (!capture.owner.isDestroyed()) await capture.owner.executeJavaScript('window.studioRecorder.stop()')
    } catch (error) { problem = error }
    return { id: await this.finish(), problem }
  }

  private async finish() {
    const capture = this.current
    if (!capture) return
    this.current = undefined
    await capture.writing?.catch(() => {})
    await capture.writeMetadata?.catch(() => {})
    try { if (capture.bytes) await capture.file.sync() }
    finally { await capture.file.close() }
    if (!capture.bytes) return
    await rename(join(capture.folder, 'source.webm.part'), join(capture.folder, 'source.webm'))
    return capture.id
  }
}
