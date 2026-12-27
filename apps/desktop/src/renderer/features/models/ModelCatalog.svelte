<script lang="ts">
  import { FolderOpen, Link2, RefreshCw } from '@lucide/svelte'
  import type { Desktop, Locale, Snapshot, WorkspaceApi } from '../../../shared/contracts'
  import type { Message, Words } from '../../../shared/i18n'
  import Button from '../../shared/ui/Button.svelte'

  let { api, snapshot, words, locale, act, refresh, selectable }: {
    api?: Desktop | WorkspaceApi; selectable?: string[]; snapshot: Snapshot; words: Words; locale: Locale
    act: (task: () => Promise<unknown>) => Promise<void>; refresh: () => Promise<void>
  } = $props()
  const groups = $derived([
    [words.speechModels, snapshot.models.filter((item) => !['dictation', 'language-id', 'segmentation', 'embedding'].includes(item.role))],
    [words.diarizationModels, snapshot.models.filter((item) => ['segmentation', 'embedding'].includes(item.role))],
    [words.dictationModels, snapshot.models.filter((item) => item.role === 'dictation' || item.role === 'language-id')],
  ] as const)
  const dictationModel = $derived(snapshot.settings.dictation_model
    ?? snapshot.models.find((item) => item.role === 'dictation' && item.ready)?.id)
  const languages = $derived(new Intl.DisplayNames([locale], { type: 'language' }))
  const size = $derived(new Intl.NumberFormat(locale, {
    maximumFractionDigits: 1, style: 'unit', unit: 'megabyte',
  }))
  let enterLink = $state(false)
  let url = $state('')
  let working = $state(false)
  let error = $state('')
  const busy = $derived(working || snapshot.model_importing)

  async function importModel(from: 'link' | 'folder') {
    if (!api || !('choose' in api) || busy) return
    working = true
    error = ''
    try {
      const folder = from === 'folder' ? await api.choose('directory') : undefined
      if (from === 'folder' && !folder) return
      await api.call('importModel', folder ? { folder } : { url: url.trim() })
      enterLink = false
      url = ''
      await refresh()
    } catch (reason) { error = (reason as Error).message }
    finally { working = false }
  }
</script>

<div class="model-list">
  <div class="row wrap toolbar">
    <Button disabled={!api || busy || snapshot.model_catalog_refreshing} onclick={() => {
      if (api) void act(async () => {
        await api.call('refreshModelCatalog')
        if (selectable) await refresh()
      })
    }}><RefreshCw />{words.modelCatalogRefresh}</Button>
    {#if !selectable}
    <Button disabled={!api || busy} onclick={() => { enterLink = !enterLink }}><Link2 />{words.modelCatalogLink}</Button>
    <Button disabled={!api || busy} onclick={() => void importModel('folder')}><FolderOpen />{words.modelCatalogFolder}</Button>
    {/if}
  </div>
  {#if !selectable}
  {#if enterLink}
    <form class="row wrap toolbar" onsubmit={(event) => { event.preventDefault(); void importModel('link') }}>
      <label class="field">{words.modelCatalogURL}<input type="url" bind:value={url} required maxlength="2048" /></label>
      <Button type="submit" tone="primary" disabled={busy || !url.trim()}>{words.modelCatalogLink}</Button>
      <Button onclick={() => { enterLink = false }}>{words.cancel}</Button>
    </form>
  {/if}
  {#if snapshot.model_importing}<p role="status">{words.modelImporting}</p>{/if}
  {#if error}<p role="alert">{error}</p>{/if}
  <p class="muted overflow">{words.paths} · {snapshot.paths.models}</p>
  {:else}
    <p class="muted">{words.archiveInstalled}</p>
  {/if}
  {#each groups as [label, models] (label)}
    {#if models.length}<h2 class="model-heading">{label}</h2>{/if}
    {#each models as model (model.id)}
      {@const canRepair = (model.role === 'dictation' || model.role === 'language-id') && !model.id.includes('--')}
      <div class="model-row">
        <div class="stack">
          <h3>{model.label ?? model.id}</h3>
          <span class="muted small" title={model.path}>
            {model.role === 'language-id' ? words.modelLanguageId : words[model.role as Message] ?? model.role}
            {model.quantization ? ' · ' + model.quantization : ''}
            {model.version ? ' · v' + model.version : ''}
            {model.bytes ? ' · ' + size.format(model.bytes / 1_000_000) : ''}
          </span>
          {#if model.languages?.length}
            <span class="small">{model.languages.map((language) => languages.of(language) ?? language).join(', ')}</span>
            {#if model.quality?.length}
              <details>
                <summary class="small">{words.modelQuality}</summary>
                <ul class="small">
                  {#each model.quality as quality}
                    <li>{languages.of(quality.language)} · {quality.wer.toLocaleString(locale)}% ·
                      {#if quality.url && api}<button class="text-link" type="button"
                        onclick={() => void act(() => api.openLink(quality.url!))}>{quality.source}</button>
                      {:else}{quality.source}{/if}
                    </li>
                  {/each}
                </ul>
              </details>
            {:else}<span class="muted small">{words.modelQualityUnknown}</span>{/if}
          {/if}
        </div>
        <span class:ok={model.ready} class="pill">{model.downloading ? words.downloading : model.ready ? words.installed : words.absent}</span>
        {#if !selectable && model.role === 'dictation'}
          <label class="check"><input type="radio" name="dictation-model" disabled={!model.ready || model.downloading}
            checked={dictationModel === model.id} onchange={() => {
              if (api) void act(() => api.call('preferences', { values: { dictation_model: model.id } }))
            }} />{words.used}</label>
        {:else if selectable ? selectable.includes(model.id) : model.quantization && model.role !== 'language-id'}
          <label class="check"><input type="radio" name="asr-model" aria-label={words.chooseModel + ' · ' + (model.label ?? model.id)}
            checked={(snapshot.settings.model ?? snapshot.default_model) === model.id} onchange={() => {
              if (api) void act(() => api.call('preferences', { values: { model: model.id } }))
            }} />{words.used}</label>
        {/if}
        {#if !selectable}
        <Button disabled={!api || model.downloading || (model.ready && !canRepair)} onclick={() => {
          if (api) void act(() => api.call('preload', { id: model.id }))
        }}>{canRepair && model.ready ? words.dictationRepair : words.download}</Button>
        {/if}
      </div>
    {/each}
  {/each}
</div>

<style>
  .model-list { padding: 20px; }
  .toolbar { margin-bottom: 14px; align-items: end; }
  form label { min-width: min(340px, 100%); }
  .model-heading { margin: 18px 0 0; font-size: 0.95rem; color: var(--muted); }
  .model-row { display: flex; flex-wrap: wrap; align-items: center; padding: 13px 0; gap: 10px; border-bottom: 1px solid var(--line); }
  .model-row .stack { gap: 4px; margin-right: auto; min-width: min(210px, 100%); flex: 1; }
  summary { cursor: pointer; }
  ul { margin: 3px 0; padding-left: 16px; }
</style>
