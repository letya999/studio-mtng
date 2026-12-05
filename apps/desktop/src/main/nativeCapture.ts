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
  bytes: number
  metadata: Record<string, unknown>
}

export class NativeCapture {
  private current?: Capture

  get active() { return this.current }

  async start(
    owner: WebContents, directory: string, mode: CaptureMode, loopback: boolean,
    metadata: Record<string, unknown> = {}, input = '',
  ) {
    if (this.current) return
    const id = randomUUID().replaceAll('-', '')
    const folder = join(directory, id)
    const started = new Date().toISOString()
    await mkdir(folder, { recursive: true })
    await writeFile(join(folder, 'capture.json'), JSON.stringify({ started, mode, metadata }), { flag: 'wx' })
    const file = await open(join(folder, 'source.webm.part'), 'wx')
    this.current = { id, folder, file, owner, mode, started: '', bytes: 0, metadata }
    try {
      await owner.executeJavaScript(
        `window.studioRecorder.start(${JSON.stringify(mode)}, ${loopback}, ${JSON.stringify(input)})`, true,
      )
      this.current.started = started
    } catch (error) {
      await this.finish()
      throw error
    }
  }

  async append(owner: WebContents, bytes: Uint8Array) {
    const capture = this.current
    if (!capture || capture.owner !== owner || !(bytes instanceof Uint8Array)
      || !bytes.byteLength || bytes.byteLength > 64 * 1024 * 1024) {
      throw new Error('No matching recording is open for this audio or video chunk.')
    }
    await capture.file.writeFile(bytes)
    capture.bytes += bytes.byteLength
  }

  async updateMetadata(metadata: Record<string, unknown>) {
    const capture = this.current
    if (!capture) return false
    capture.metadata = { ...capture.metadata, ...metadata }
    await writeFile(join(capture.folder, 'capture.json'), JSON.stringify({
      started: capture.started || new Date().toISOString(), mode: capture.mode, metadata: capture.metadata,
    }))
    return true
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
    try { if (capture.bytes) await capture.file.sync() }
    finally { await capture.file.close() }
    if (!capture.bytes) return
    await rename(join(capture.folder, 'source.webm.part'), join(capture.folder, 'source.webm'))
    return capture.id
  }
}
