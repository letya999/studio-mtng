import { randomUUID } from 'node:crypto'
import { constants } from 'node:fs'
import { access, lstat, mkdir, open, readdir, rename, rm, stat, writeFile } from 'node:fs/promises'
import { homedir } from 'node:os'
import { delimiter, isAbsolute, join } from 'node:path'
import type { HarnessDetails, PluginUpdate, SummaryAgent } from '../shared/contracts'

const extension = '.json'
const legacyExtension = '.studioharness'
const maxManifest = 64 * 1024
const idPattern = /^[a-z][a-z0-9-]{0,29}$/
const clean = (value: unknown, limit: number): value is string =>
  typeof value === 'string' && value.length <= limit && !/[\x00-\x1f\x7f]/.test(value)

export type HarnessManifest = {
  api: 1; id: string; name: string; version: string; kind: 'api' | 'cli'
  description?: string; description_ru?: string
  models?: Record<string, string>; reasoningLevels?: string[]
  detect?: { executable: string; directories: string[] }
  args?: string[]; modelArgs?: string[]; reasoningArgs?: string[]
  output?: 'text' | 'file-or-text' | 'json-lines'; stdin?: boolean; timeout?: number
  env?: Record<string, string>; login?: string; directAnswer?: boolean
  requireStdout?: boolean; sandboxError?: boolean
}
const general = new Set(['api', 'id', 'name', 'version', 'kind', 'description', 'description_ru', 'models', 'reasoningLevels'])
const cli = new Set(['detect', 'args', 'modelArgs', 'reasoningArgs', 'output', 'stdin', 'timeout',
  'env', 'login', 'directAnswer', 'requireStdout', 'sandboxError'])

export function parseHarness(content: Buffer): HarnessManifest {
  if (content.length > maxManifest) throw new Error('The harness plugin file is too large.')
  const bad = () => new Error('Choose a valid Studio harness plugin manifest.')
  let parsed: unknown
  try { parsed = JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(content)) } catch { throw bad() }
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) throw bad()
  const value = parsed as Record<string, unknown>
  if (value.api !== 1 || !clean(value.id, 30) || !idPattern.test(value.id)
      || !clean(value.name, 100) || !value.name.trim()
      || !clean(value.version, 24) || !/^\d+\.\d+\.\d+$/.test(value.version)
      || (value.kind !== 'cli' && value.kind !== 'api')
      || (value.description !== undefined && !clean(value.description, 320))
      || (value.description_ru !== undefined && !clean(value.description_ru, 320))
      || Object.keys(value).some((key) => !general.has(key) && !(value.kind === 'cli' && cli.has(key)))) throw bad()
  if (value.models !== undefined) {
    if (!value.models || typeof value.models !== 'object' || Array.isArray(value.models)) throw bad()
    const entries = Object.entries(value.models)
    if (entries.length > 60 || entries.some(([id, label]) =>
      !clean(id, 160) || !id.trim() || !clean(label, 100) || !label.trim())) throw bad()
  }
  if (value.reasoningLevels !== undefined && (!Array.isArray(value.reasoningLevels)
      || value.reasoningLevels.length > 16 || value.reasoningLevels.some((level) => !clean(level, 40) || !level.trim()))) throw bad()
  if (value.kind === 'api') return value as HarnessManifest
  for (const key of ['args', 'modelArgs', 'reasoningArgs']) {
    const items = value[key]
    if (items !== undefined && (!Array.isArray(items) || items.length > 80
        || items.some((item) => !clean(item, 2048)))) throw bad()
  }
  for (const key of ['stdin', 'directAnswer', 'requireStdout', 'sandboxError']) {
    if (value[key] !== undefined && typeof value[key] !== 'boolean') throw bad()
  }
  if (value.output !== undefined && (typeof value.output !== 'string'
      || !['text', 'file-or-text', 'json-lines'].includes(value.output))) throw bad()
  if (value.timeout !== undefined && (typeof value.timeout !== 'number'
      || !Number.isInteger(value.timeout) || value.timeout < 5 || value.timeout > 300)) throw bad()
  if (value.login !== undefined && !clean(value.login, 160)) throw bad()
  const detect = value.detect as HarnessManifest['detect']
  if (detect !== undefined && (!detect || typeof detect !== 'object'
      || Object.keys(detect).length !== 2 || !clean(detect.executable, 80)
      || !/^[a-z0-9][a-z0-9_-]*$/i.test(detect.executable) || !Array.isArray(detect.directories)
      || detect.directories.length > 20 || detect.directories.some((folder) =>
        !clean(folder, 180) || folder.split('/').some((part) =>
          !/^[\w .-]+$/.test(part) || part === '.' || part === '..')))) throw bad()
  if (value.env !== undefined) {
    if (!detect || !value.env || typeof value.env !== 'object' || Array.isArray(value.env)) throw bad()
    const prefix = detect.executable.toUpperCase().replace(/-/g, '_') + '_'
    if (Object.entries(value.env).some(([key, item]) => !/^[A-Z][A-Z0-9_]{1,96}$/.test(key)
      || !key.startsWith(prefix) || !clean(item, 8192))) throw bad()
    if (/^(NODE|BUN|PYTHON|ELECTRON|LD|DYLD)_/.test(prefix)) throw bad()
  }
  return value as HarnessManifest
}

async function readManifest(path: string) {
  const info = await lstat(path)
  if (!info.isFile() || info.size > maxManifest) throw new Error('Choose a regular harness plugin file.')
  const file = await open(path, 'r')
  try {
    const buffer = Buffer.alloc(maxManifest + 1)
    let length = 0
    while (length < buffer.length) {
      const { bytesRead } = await file.read(buffer, length, buffer.length - length, length)
      if (!bytesRead) break
      length += bytesRead
    }
    return parseHarness(buffer.subarray(0, length))
  } finally { await file.close() }
}

export function harnessDetails(plugin: HarnessManifest): HarnessDetails {
  const { id, name, version, kind, models, reasoningLevels } = plugin
  return { id, name, version, kind, models, reasoningLevels, executable: plugin.detect?.executable,
    reasoning: kind === 'api' || id === 'custom' || Boolean(reasoningLevels || plugin.reasoningArgs?.length) }
}

function harnessUpdate(prior: HarnessManifest | undefined, next: HarnessManifest): PluginUpdate {
  const command = (value: HarnessManifest) => [
    value.detect?.executable ?? '', value.detect?.directories ?? [], value.args ?? [],
    value.modelArgs ?? [], value.reasoningArgs ?? [], value.stdin ?? false, value.output ?? 'text',
    Object.entries(value.env ?? {}).sort(([left], [right]) => left.localeCompare(right)),
  ]
  const changed = prior && next.kind === 'cli' && JSON.stringify(command(prior)) !== JSON.stringify(command(next))
  return { previous: prior?.version ?? '', reconnect: false,
    additions: changed ? [{ kind: 'command', value: next.detect?.executable ?? '' }] : [] }
}

export class HarnessPlugins {
  private catalogLoad?: Promise<Map<string, HarnessManifest>>
  private initialization?: Promise<void>

  constructor(private readonly directory?: string, readonly packageDirectory?: string,
    private readonly inspect?: (path: string) => Promise<unknown>, private readonly migrateExisting = false) {}

  async packaged() {
    if (!this.catalogLoad) {
      this.catalogLoad = this.readCatalog().catch((reason) => {
        this.catalogLoad = undefined
        throw reason
      })
    }
    return this.catalogLoad
  }

  private async readCatalog() {
    const packages = new Map<string, HarnessManifest>()
    const directory = this.packageDirectory
    const inspect = this.inspect
    if (!directory || !inspect) return packages
    let files: string[]
    try { files = await readdir(directory) }
    catch (reason) {
      if ((reason as NodeJS.ErrnoException).code === 'ENOENT') return packages
      throw reason
    }
    for (const name of files.sort()) {
      if (!name.endsWith('.stplug') || !idPattern.test(name.slice(0, -7))) continue
      try {
        const manifest = parseHarness(Buffer.from(JSON.stringify(await inspect(join(directory, name)))))
        if (manifest.id + '.stplug' === name) packages.set(manifest.id, manifest)
      } catch { /* A damaged supplied package does not prevent using installed plugins. */ }
    }
    return packages
  }

  async packagePath(id: string) {
    if (!this.packageDirectory || !(await this.packaged()).has(id)) {
      throw new Error('Choose a harness package supplied with Studio.')
    }
    return join(this.packageDirectory, id + '.stplug')
  }

  initialize() {
    if (!this.initialization) {
      this.initialization = this.migrate().catch((reason) => {
        this.initialization = undefined
        throw reason
      })
    }
    return this.initialization
  }

  private async migrate() {
    if (!this.directory || !this.packageDirectory) return
    const receipt = join(this.directory, '.packages-v1')
    try { await access(receipt); return }
    catch (reason) { if ((reason as NodeJS.ErrnoException).code !== 'ENOENT') throw reason }
    const catalog = await this.packaged()
    if (!catalog.size) return
    await mkdir(this.directory, { recursive: true })
    if (this.migrateExisting) {
      const existing = new Set(await readdir(this.directory))
      for (const [id, manifest] of catalog) {
        if (!existing.has(id + extension) && !existing.has(id + legacyExtension)) {
          await this.write(manifest, this.directory)
        }
      }
    }
    await writeFile(receipt, '', { mode: 0o600 })
  }

  async list() {
    await this.initialize()
    const items = new Map<string, HarnessManifest>()
    if (!this.directory) return items
    let names: string[]
    try { names = await readdir(this.directory) }
    catch (error) {
      if ((error as NodeJS.ErrnoException).code === 'ENOENT') return items
      throw error
    }
    names.sort()
    for (const suffix of [legacyExtension, extension]) {
      for (const name of names) {
        if (!name.endsWith(suffix)) continue
        try {
          const manifest = await readManifest(join(this.directory, name))
          const prior = items.get(manifest.id)
          if (name === manifest.id + suffix && (!prior || prior.kind === manifest.kind)) {
            items.set(manifest.id, manifest)
          }
        } catch { /* One malformed manifest does not hide the installed harnesses. */ }
      }
    }
    return items
  }

  async preview(value: unknown) {
    const manifest = parseHarness(Buffer.from(JSON.stringify(value ?? null)))
    const prior = (await this.list()).get(manifest.id)
    if (prior && prior.kind !== manifest.kind) throw new Error('An update cannot change the harness connection type.')
    return { ...harnessDetails(manifest),
      description: manifest.description, description_ru: manifest.description_ru,
      environment: Object.keys(manifest.env ?? {}).sort(), update: harnessUpdate(prior, manifest) }
  }

  async install(value: unknown, approve = false, expected?: PluginUpdate) {
    if (!this.directory) throw new Error('The harness plugin directory is unavailable.')
    const content = Buffer.from(JSON.stringify(value ?? null))
    const manifest = parseHarness(content)
    const previous = (await this.list()).get(manifest.id)
    if (previous && previous.kind !== manifest.kind) {
      throw new Error('An update cannot change the harness connection type.')
    }
    const update = harnessUpdate(previous, manifest)
    if (expected && JSON.stringify(expected) !== JSON.stringify(update)) {
      throw new Error('The installed plugin changed. Review the update again.')
    }
    if (update.additions.length && !approve) {
      throw new Error('Review and confirm the plugin’s new access before updating.')
    }
    await this.write(manifest, this.directory)
    return harnessDetails(manifest)
  }

  private async write(manifest: HarnessManifest, directory: string) {
    await mkdir(directory, { recursive: true })
    const temporary = join(directory, '.' + randomUUID() + '.tmp')
    try {
      await writeFile(temporary, JSON.stringify(manifest), { flag: 'wx', mode: 0o600 })
      await rename(temporary, join(directory, manifest.id + extension))
    } finally { await rm(temporary, { force: true }) }
  }

  async remove(id: string) {
    await this.initialize()
    if (!this.directory || !idPattern.test(id)) {
      throw new Error('Choose an installed harness plugin.')
    }
    await rm(join(this.directory, id + legacyExtension), { force: true })
    await rm(join(this.directory, id + extension), { force: true })
  }
}

export async function executable(path: string) {
  if (!isAbsolute(path) || (process.platform === 'win32' && !/\.(exe|com)$/i.test(path))) return false
  try { await access(path, constants.X_OK); return (await stat(path)).isFile() }
  catch { return false }
}

export async function discoverHarnesses(plugins: Iterable<HarnessManifest>, search = process.env.PATH ?? '') {
  const entries = await Promise.all(Array.from(plugins, async (plugin): Promise<SummaryAgent | undefined> => {
    const hint = plugin.detect
    if (plugin.kind !== 'cli' || !hint) return
    const roots = [...search.split(delimiter).filter(isAbsolute), ...hint.directories.map((path) => join(homedir(), path))]
    const names = process.platform === 'win32' ? [hint.executable + '.exe', hint.executable + '.com'] : [hint.executable]
    for (const root of new Set(roots)) {
      for (const file of names) {
        const path = join(root, file)
        if (await executable(path)) return {
          id: 'cli:' + plugin.id, kind: 'cli', name: plugin.name, adapter: plugin.id,
          executable: path, args: [], model: '', reasoning: '', detected: true,
        }
      }
    }
  }))
  return entries.filter((entry) => entry !== undefined)
}
