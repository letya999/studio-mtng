<script lang="ts">
  import { onMount } from 'svelte'
  import { CalendarDays, Download, FolderOpen, PackagePlus, Settings2, Terminal, Trash2 } from '@lucide/svelte'
  import type { Desktop, Snapshot, StudioPluginPreview, StudioPluginTarget, SummarySettings } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import PluginInstaller from '../../entities/plugins/PluginInstaller.svelte'
  import ActionMenu from '../../shared/ui/ActionMenu.svelte'
  import Button from '../../shared/ui/Button.svelte'
  import Modal from '../../shared/ui/Modal.svelte'

  let { api, words, snapshot, refresh, openHarness, server = false, readonly = false }: {
    api: Pick<Desktop, 'call'>; server?: boolean; readonly?: boolean; words: Words; snapshot: Snapshot; refresh: () => Promise<void>; openHarness?: (id: string) => void
  } = $props()
  type Plugin = StudioPluginTarget & { name: string; version: string }
  type Flow = { kind: 'review'; candidate: StudioPluginPreview } | { kind: 'remove'; plugin: Plugin }
  let flow = $state<Flow>()
  let summary = $state<SummarySettings>()
  let issue = $state('')
  let message = $state('')
  let busy = $state(false)
  let checking = $state(false)
  const calendars = $derived((snapshot.calendar_plugins ?? []).map((plugin) => ({ ...plugin, type: 'calendar' as const })))
  const harnesses = $derived((summary?.harnesses ?? []).map((plugin) => ({ ...plugin, type: 'harness' as const })))
  const packages = $derived([
    ...(summary?.harnessPackages ?? []).map(plugin => ({ ...plugin, type: 'harness' as const })),
    ...(summary?.calendarPackages ?? []).map(plugin => ({ ...plugin, type: 'calendar' as const })),
  ])
  const available = $derived(packages.filter(pkg => ![...calendars, ...harnesses]
    .some(plugin => plugin.id === pkg.id && plugin.type === pkg.type)))
  const supplied = $derived(summary?.calendarPackages?.length ? words.pluginCatalog : words.pluginSupplied)
  const updates = $derived(new Set(harnesses.filter((plugin) => packages.some((pkg) => pkg.id === plugin.id &&
    pkg.version.localeCompare(plugin.version, 'en', { numeric: true }) > 0)).map(({ id }) => id)))

  async function refreshHarnesses() {
    summary = await api.call<SummarySettings>('summarySettings')
  }

  async function run(action: () => Promise<void>) {
    if (busy) return
    busy = true
    issue = ''
    message = ''
    try { await action() }
    catch (error) {
      issue = (error instanceof Error ? error.message : String(error))
        .replace(/^Error invoking remote method 'studio:call': (?:Error: )?/, '')
    }
    finally { busy = false }
  }
  onMount(() => { void run(refreshHarnesses) })

  function choose(target?: StudioPluginTarget, packaged = false) {
    void run(async () => {
      checking = true
      try {
        const candidate = await api.call<StudioPluginPreview | null>('previewStudioPlugin',
          target && { id: target.id, type: target.type, ...(packaged ? { packaged } : {}) })
        if (candidate) flow = { kind: 'review', candidate }
      } finally { checking = false }
    })
  }

  function close() {
    if (busy) return
    if (flow?.kind === 'review') {
      void api.call('cancelStudioPlugin', { digest: flow.candidate.digest }).catch(() => {})
    }
    flow = undefined
    issue = ''
  }

  function install(candidate: StudioPluginPreview, approve: boolean) {
    void run(async () => {
      await api.call('installStudioPlugin', { digest: candidate.digest, approve })
      flow = undefined
      message = (candidate.update.previous ? words.pluginUpdated : words.pluginInstalled)
        .replace('{name}', candidate.manifest.name)
      if (candidate.type === 'calendar') await refresh()
      else await refreshHarnesses()
    })
  }

  function askRemove(plugin: Plugin) {
    issue = ''
    message = ''
    flow = { kind: 'remove', plugin }
  }

  function remove(plugin: Plugin) {
    void run(async () => {
      await api.call('removeStudioPlugin', { id: plugin.id, type: plugin.type })
      flow = undefined
      message = words.pluginRemoved.replace('{name}', plugin.name)
      if (plugin.type === 'calendar') await refresh()
      else await refreshHarnesses()
    })
  }

  function connections(plugin: Plugin) {
    return plugin.type === 'calendar'
      ? (snapshot.calendar_accounts ?? snapshot.accounts).filter(({ calendar_plugin }) => calendar_plugin === plugin.id)
        .map(({ name, email }) => name || email)
      : (summary?.agents ?? []).filter(({ adapter }) => adapter === plugin.id).map(({ name }) => name)
  }
</script>

{#snippet list(plugins: Plugin[], label: string, empty: string)}
  <section class="plugin-group" aria-label={label}>
    <h3>{label}</h3>
    {#each plugins as plugin (plugin.id)}
      <div class="plugin-row">
        <strong class="row">
          {#if plugin.type === 'calendar'}<CalendarDays />{:else}<Terminal />{/if}{plugin.name}
        </strong>
        <small class="version muted">{plugin.version}</small>
        {#if !readonly}
        <div class="actions">
          <ActionMenu id={'plugin-' + plugin.type + '-' + plugin.id} log="plugin.actions"
            label={words.pluginActions + ' · ' + plugin.name}>
            {#if plugin.type === 'harness' && openHarness}
              <button type="button" role="menuitem" disabled={busy} onclick={() => openHarness?.(plugin.id)}>
                <Settings2 />{words.harnessConfigureConnection}</button>
            {/if}
            {#if plugin.type === 'harness' && updates.has(plugin.id)}
              <button type="button" role="menuitem" disabled={busy} onclick={() => choose(plugin, true)}>
                <Download />{words.pluginUpdateFromStudio}</button>
            {/if}
            <button type="button" role="menuitem" disabled={busy} onclick={() => choose(plugin)}>
              <Download />{words.pluginUpdateFile}</button>
            <button type="button" role="menuitem" class="delete" disabled={busy} onclick={() => askRemove(plugin)}>
              <Trash2 />{words.removeCalendarPlugin}</button>
          </ActionMenu>
        </div>
        {/if}
      </div>
    {:else}
      <p class="muted empty">{empty}</p>
    {/each}
  </section>
{/snippet}

<section class="plugin-settings" data-ui>
  <div class="description">
    {#if calendars.length || harnesses.length}<h2>{words.harnessPlugins}</h2>{/if}
    <p class="muted">{readonly ? words.desktopPlugins : words.pluginsHint}</p>
  </div>
  <div class="catalog">
    {#if !readonly}
    <div class="toolbar row spread">
      <div>
        {#if checking}<small class="muted" role="status">{words.pluginChecking}</small>{/if}
        {#if message}<small role="status">{message}</small>{/if}
      </div>
      <button type="button" class="text-link row" disabled={busy} onclick={() => choose()}>
        <PackagePlus />{words.installStudioPlugin}
      </button>
    </div>
    {/if}
    {#if issue && !flow}<p class="issue" role="alert">{issue}</p>{/if}
    {#if calendars.length || !available.length}
      {@render list(calendars, words.pluginCalendars, words.noCalendarPlugins)}
    {/if}
    {#if harnesses.length || !available.length}
      {@render list(harnesses, words.aiAgents, !summary && busy ? words.pluginLoading : words.noHarnessPlugins)}
    {/if}
    {#if !readonly && (available.length || (!server && packages.length))}
      <section class="plugin-group" aria-label={supplied}>
        <div class="row spread wrap">
          <h3>{supplied}</h3>
          {#if !server}
          <button type="button" class="text-link row" disabled={busy}
            onclick={() => void run(async () => { await api.call('openHarnessPackages') })}>
            <FolderOpen />{words.pluginFileFolder}
          </button>
          {/if}
        </div>
        {#each available as plugin (plugin.type + ':' + plugin.id)}
          <div class="plugin-row">
            <strong class="row">{#if plugin.type === 'calendar'}<CalendarDays />{:else}<Terminal />{/if}{plugin.name}</strong>
            <small class="version muted">{plugin.version}</small>
            <button type="button" class="text-link actions" disabled={busy}
              aria-label={words.pluginInstallConfirm + ' · ' + plugin.name}
              onclick={() => choose(plugin, true)}>{words.pluginInstallConfirm}</button>
          </div>
        {/each}
      </section>
    {/if}
  </div>
</section>

{#if flow?.kind === 'review'}
  <PluginInstaller candidate={flow.candidate} {words} locale={snapshot.settings.locale} {busy} {issue}
    {close} confirm={(approve) => { if (flow?.kind === 'review') install(flow.candidate, approve) }} />
{:else if flow?.kind === 'remove'}
  {@const plugin = flow.plugin}
  {@const affected = connections(plugin)}
  <Modal title={words.removeCalendarPlugin} label={words.close} {close}>
    <div class="form">
      <strong>{plugin.name} · {plugin.version}</strong>
      <p>{plugin.type === 'calendar' ? words.calendarRemovePluginDetail : words.pluginConnectionsIntact}</p>
      {#if affected.length}
        <div><strong>{words.pluginAffected}</strong><ul class="affected">
          {#each affected as connection}<li>{connection}</li>{/each}
        </ul></div>
      {/if}
      {#if issue}<p class="issue" role="alert">{issue}</p>{/if}
      <div class="modal-footer">
        <Button disabled={busy} onclick={close}>{words.cancel}</Button>
        <Button tone="record" disabled={busy} onclick={() => remove(plugin)}>{words.removeCalendarPlugin}</Button>
      </div>
    </div>
  </Modal>
{/if}

<style>
  .plugin-settings { display: grid; grid-template-columns: minmax(0, 1fr); gap: 10px; padding: 16px 0; }
  .description h2 { font-size: 16px; }
  .description p { margin-top: 5px; font-size: 13px; }
  .catalog, .plugin-row > * { min-width: 0; }
  .toolbar { border-block-end: 1px solid var(--line); padding-bottom: 10px; gap: 8px 15px; flex-wrap: wrap; }
  .toolbar button { margin-inline-start: auto; gap: 6px; }
  .plugin-group { margin-top: 17px; }
  .plugin-group + .plugin-group { margin-top: 22px; }
  .plugin-group h3 { font-size: 15px; margin-block-end: 5px; }
  .plugin-row { display: grid; grid-template-columns: minmax(0, 1fr) minmax(45px, 17%) minmax(74px, 13%);
    gap: 10px; align-items: center; min-height: 43px; padding: 2px 4px; border-block-end: 1px solid var(--line); }
  .plugin-row strong { gap: 10px; overflow-wrap: anywhere; }
  .plugin-row strong :global(svg) { color: var(--muted); flex: none; }
  .actions { justify-self: end; max-width: 100%; }
  .version { font-variant-numeric: tabular-nums; }
  .empty { padding-block: 9px; font-size: 13px; }
  .delete, .issue { color: var(--danger); }
  .issue, .affected li { overflow-wrap: anywhere; }
  .affected { margin: 4px 0 0; padding-inline-start: 20px; }
</style>
