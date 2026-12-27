import { existsSync } from 'node:fs'
import { join } from 'node:path'
import { app, dialog, shell } from 'electron'
import type { StudioPluginPreview, StudioPluginTarget } from '../shared/contracts'
import type { DesktopHost } from './desktopHost'
import { data } from './engine'
import { HarnessPlugins } from './harnessPlugins'
import { reviewWasm } from '../shared/pluginReview'

export function createPluginCommands(host: DesktopHost) {
  const { engine } = host
  let selectedPlugin: { path: string; preview: StudioPluginPreview } | undefined
  let pluginBusy = false
  type InspectedPlugin = Omit<Extract<StudioPluginPreview, { type: 'calendar' }>, 'module'> & { wasm: string } |
    { type: 'harness'; manifest: Record<string, unknown>; digest: string; source: string }

  const harnessPackageDirectory = join(app.isPackaged ? process.resourcesPath : join(app.getAppPath(), 'resources'),
    'harness-packages')
  const harnessPlugins = new HarnessPlugins(join(data, 'harness-plugins'), harnessPackageDirectory,
    async (path) => {
      const inspected = await engine.call<InspectedPlugin>('inspectStudioPlugin', { path })
      if (inspected.type !== 'harness') throw new Error('The supplied package is not a harness.')
      return inspected.manifest
    }, existsSync(join(data, 'studio.sqlite3')))

  function pluginTarget(fields: Record<string, unknown>): StudioPluginTarget {
    if ((fields.type !== 'calendar' && fields.type !== 'harness') || typeof fields.id !== 'string') {
      throw new Error('Choose an installed plugin.')
    }
    return { type: fields.type, id: fields.id }
  }

  async function pluginOperation<T>(action: () => Promise<T>): Promise<T> {
    if (pluginBusy) throw new Error('Wait for the current plugin operation to finish.')
    pluginBusy = true
    try { return await action() }
    finally { pluginBusy = false }
  }

  const preview = (fields: Record<string, unknown>) => pluginOperation(async () => {
    selectedPlugin = undefined
    const target = fields.type === undefined ? undefined : pluginTarget(fields)
    let path: string
    if (fields.packaged === true && target?.type === 'harness') path = await harnessPlugins.packagePath(target.id)
    else {
      const options: Electron.OpenDialogOptions = { properties: ['openFile'],
        filters: [{ name: 'Studio plugin', extensions: ['stplug', 'studioplugin', 'studioharness'] }] }
      const result = host.main ? await dialog.showOpenDialog(host.main, options) : await dialog.showOpenDialog(options)
      if (result.canceled || !result.filePaths[0]) return null
      path = result.filePaths[0]
    }
    const inspected = await engine.call<InspectedPlugin>('inspectStudioPlugin', { path })
    if (target && (target.type !== inspected.type || target.id !== inspected.manifest.id)) {
      throw new Error('Choose a package for the plugin you are updating.')
    }
    let preview: StudioPluginPreview
    if (inspected.type === 'calendar') {
      const { wasm, ...metadata } = inspected
      preview = { ...metadata, module: await reviewWasm(wasm) }
    } else {
      const { environment, update, ...manifest } = await harnessPlugins.preview(inspected.manifest)
      preview = { type: 'harness', digest: inspected.digest, source: inspected.source, manifest, update, environment }
    }
    selectedPlugin = { path, preview }
    return preview
  })

  const install = (fields: Record<string, unknown>) => pluginOperation(async () => {
    const selected = selectedPlugin
    if (!selected || selected.preview.digest !== fields.digest) throw new Error('Choose the plugin again.')
    if (selected.preview.type === 'calendar' && selected.preview.module.problem) {
      throw new Error('The calendar module failed the plugin review.')
    }
    const { path, preview: { digest, update, type } } = selected
    const approve = fields.approve === true
    if (update.additions.length && !approve) throw new Error('Confirm the additional access to update the plugin.')
    if (type === 'calendar') {
      const { blocked: _, ...expected } = update
      await engine.call('calendarPluginInstall', { path, digest, approve, expected })
    } else {
      const checked = await engine.call<InspectedPlugin>('inspectStudioPlugin', { path, digest })
      await harnessPlugins.install(checked.manifest, approve, update)
    }
    selectedPlugin = undefined
  })

  const remove = (fields: Record<string, unknown>) => pluginOperation(async () => {
    const target = pluginTarget(fields)
    selectedPlugin = undefined
    if (target.type === 'calendar') await engine.call('calendarPluginRemove', { plugin: target.id })
    else {
      const installed = (await harnessPlugins.list()).get(target.id)
      if (!installed) throw new Error('Choose an installed harness plugin.')
      await harnessPlugins.remove(target.id)
    }
  })

  function cancel(fields: Record<string, unknown>) {
    if (!pluginBusy && fields.digest === selectedPlugin?.preview.digest) selectedPlugin = undefined
  }

  async function openPackages() {
    const issue = await shell.openPath(harnessPackageDirectory)
    if (issue) throw new Error(issue)
  }

  return { harnessPlugins, preview, cancel, install, remove, openPackages }
}
