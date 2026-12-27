<script lang="ts">
  import { onMount } from 'svelte'
  import { Bot, FolderOpen, Pencil, Plus, RefreshCw, Star, Terminal, Trash2 } from '@lucide/svelte'
  import type { Desktop, WorkspaceApi, HarnessDetails, SummaryAgent, SummarySettings } from '../../../shared/contracts'
  import { modelLabel, modelValue, reasoningLabel, reasoningOptions } from '../../../shared/agentLabels'
  import type { Words } from '../../../shared/i18n'
  import Button from '../../shared/ui/Button.svelte'
  import Modal from '../../shared/ui/Modal.svelte'

  let { api, words, initialHarness = '', openPlugins, openPrompts }: {
    api: Desktop | WorkspaceApi; openPrompts?: () => void; words: Words; initialHarness?: string; openPlugins?: () => void
  } = $props()
  let config = $state<SummarySettings>()
  let agent = $state<SummaryAgent>()
  let remove = $state<SummaryAgent>()
  let message = $state('')
  let editError = $state('')
  let saving = $state(false)
  let key = $state('')
  let clearKey = $state(false)
  let argumentsText = $state('')
  let model = $state('')
  let effort = $state('')
  let custom = $state('')
  const available = $derived(config?.harnesses ?? [])
  const adapters = $derived(available.filter((plugin) => plugin.kind === agent?.kind))
  const selected = $derived(adapters.find((plugin) => plugin.id === agent?.adapter))
  const efforts = $derived(reasoningOptions(words, selected?.reasoningLevels))

  async function action(fn?: () => Promise<unknown>) {
    message = ''
    try {
      await fn?.()
      config = await api.call<SummarySettings>('summarySettings')
    } catch (error) { message = (error as Error).message }
  }
  onMount(() => { void action().then(() => {
    const plugin = available.find(({ id }) => id === initialHarness)
    if (!plugin) return
    const matching = (config?.agents ?? []).filter(({ adapter }) => adapter === plugin.id)
    edit(plugin.kind, matching.length === 1 ? matching[0] : undefined, plugin)
  }) })

  function detectedPath(id: string) {
    return (config?.agents ?? []).find((item) => item.adapter === id && item.detected)?.executable ?? ''
  }

  function edit(kind: SummaryAgent['kind'], value?: SummaryAgent, plugin?: HarnessDetails) {
    const preferred = kind === 'cli' ? 'custom' : 'openai-compatible'
    const choice = plugin ?? available.find(({ id }) => id === preferred) ??
      available.find((entry) => entry.kind === kind)
    key = ''
    clearKey = false
    editError = ''
    argumentsText = value?.args?.join('\n') ?? ''
    agent = { ...(value ?? {
      id: '', name: plugin?.name ?? '', kind, adapter: choice?.id ?? '',
      executable: kind === 'cli' && choice ? detectedPath(choice.id) : '', base_url: '', model: '', reasoning: '',
    }) }
    const installed = available.find(({ id }) => id === agent?.adapter)
    model = modelLabel(agent.model, installed?.models)
    effort = Object.hasOwn(reasoningOptions(words, installed?.reasoningLevels), agent.reasoning) ? agent.reasoning : 'custom'
    custom = effort === 'custom' ? agent.reasoning : ''
  }

  function changeAdapter(id: string) {
    if (!agent || agent.adapter === id) return
    const reasoning = effort === 'custom' ? custom : effort
    const plugin = adapters.find((item) => item.id === id)
    model = modelValue(model, agent.model, selected?.models)
    agent.adapter = id
    if (agent.kind === 'cli') agent.executable = detectedPath(id)
    effort = Object.hasOwn(reasoningOptions(words, plugin?.reasoningLevels), reasoning) ? reasoning : 'custom'
    custom = effort === 'custom' ? reasoning : ''
  }

  async function chooseCli() {
    try {
      if (!('choose' in api)) return
      const path = await api.choose('agent')
      if (agent && path) agent.executable = path
    } catch (error) { editError = (error as Error).message }
  }

  async function save(event: SubmitEvent) {
    event.preventDefault()
    if (saving || !agent || !selected) return
    saving = true
    editError = ''
    try {
      await api.call('saveSummaryAgent', {
        ...agent, key, clear_key: clearKey, model: modelValue(model, agent.model, selected.models),
        reasoning: !selected.reasoning ? agent.reasoning : effort === 'custom' ? custom : effort,
        args: argumentsText.split('\n').map((arg) => arg.trim()).filter(Boolean),
      })
      key = ''
      agent = undefined
      await action()
    } catch (error) { editError = (error as Error).message }
    finally { saving = false }
  }

</script>

<div class="stack configuration">
  <div class="row wrap">
    {#if 'choose' in api || config?.harnesses}
    <Button tone="primary" disabled={!available.some(({ kind }) => kind === 'api')}
      onclick={() => edit('api')}><Plus />{words.addApiAgent}</Button>
    {/if}
    {#if 'choose' in api}
    <Button disabled={!available.some(({ kind }) => kind === 'cli')} onclick={() => edit('cli')}><Terminal />{words.addCliAgent}</Button>
    <Button onclick={() => void action()}><RefreshCw />{words.detectAgents}</Button>
    {:else}
      <Button onclick={() => void action()}><RefreshCw />{words.sync}</Button>
      <Button onclick={openPrompts}>{words.prompts}</Button>
    {/if}
    {#if openPlugins}<button type="button" class="text-link" onclick={openPlugins}>{words.plugins}</button>{/if}
  </div>
  {#if message}<p class="small overflow" role="alert">{message}</p>{/if}
  {#each config?.agents ?? [] as item (item.id)}
    {@const active = item.id === config?.default_agent}
    {@const plugin = available.find(({ id }) => id === item.adapter)}
    <div class="config-row">
      <div class="stack">
        <div class="row wrap">{#if item.kind === 'cli'}<Terminal />{:else}<Bot />{/if}<strong>{item.name}</strong>
          {#if active}<span class="pill info">{words.currentDefault}</span>{/if}
          {#if item.detected}<span class="small muted">{words.detectedHere}</span>{/if}
          {#if item.harnessMissing}<span class="small muted">{words.calendarPluginUnavailable}</span>{/if}
        </div>
        <p class="small muted overflow">{[item.kind === 'cli' ? 'CLI' : 'API', modelLabel(item.model, plugin?.models),
          item.reasoning && plugin?.reasoning !== false ? reasoningLabel(item.reasoning, words) : ''].filter(Boolean).join(' · ')}</p>
        <p class="small muted overflow">{item.executable ?? item.base_url}</p>
      </div>
      {#if 'choose' in api || item.adapter && config?.harnesses}
      <div class="row wrap">
        {#if !active && !item.harnessMissing}<Button onclick={() => void action(() => api.call('summaryDefault', { kind: 'agent', id: item.id }))}><Star />{words.setDefault}</Button>{/if}
        <Button tone="icon" label={words.editAgent} onclick={() => edit(item.kind, item)}><Pencil /></Button>
        {#if !item.detected}<Button tone="icon" label={words.deleteItem} onclick={() => { remove = item }}><Trash2 /></Button>{/if}
      </div>
      {/if}
    </div>
  {:else}
    {#if config}<p class="muted">{words.noAgents}</p>{/if}
    {#if openPrompts}<p class="muted">{words.archiveAiHint}</p>{/if}
  {/each}
</div>

{#if agent}
  <Modal title={agent.id ? words.editAgent : agent.kind === 'cli' ? words.addCliAgent : words.addApiAgent}
    label={words.close} close={() => { if (!saving) { agent = undefined; key = '' } }}>
    <form class="form" onsubmit={save}>
      <label class="field">{words.agentName}<input bind:value={agent.name} maxlength="120" required /></label>
      <label class="field">{words.agentAdapter}
          <select value={agent.adapter} onchange={(event) => changeAdapter(event.currentTarget.value)}>
            {#if !selected}<option value={agent.adapter}>{agent.adapter} · {words.calendarPluginUnavailable}</option>{/if}
            {#each adapters as plugin (plugin.id)}
              <option value={plugin.id}>{plugin.id === 'custom' ? words.agentCustom : plugin.name}</option>
            {/each}
          </select>
      </label>
      {#if agent.kind === 'cli'}
        <div class="row path-field">
          <label class="field">{words.agentPath}<input bind:value={agent.executable} required /></label>
          <Button tone="icon" label={words.agentPath} onclick={() => void chooseCli()}><FolderOpen /></Button>
        </div>
        <label class="field">{words.agentArgs}
          <textarea bind:value={argumentsText} rows="3"></textarea>
          <small class="muted">{words.agentArgsHint}</small>
        </label>
      {:else}
        <label class="field">{words.apiUrl}<input type="url" bind:value={agent.base_url} placeholder="https://api.openai.com/v1" required /></label>
        <label class="field">{words.apiKey}<input type="password" bind:value={key} autocomplete="new-password"
          placeholder={agent.has_key ? words.apiKeySaved : undefined} disabled={clearKey} /></label>
        {#if agent.has_key}<label class="check"><input type="checkbox" bind:checked={clearKey} />{words.apiClearKey}</label>{/if}
      {/if}

      <div class="form-grid">
        <label class="field">{words.agentModel}
          <input bind:value={model} list="agent-model-names" required={agent.kind === 'api'} maxlength="160" />
        </label>
        <datalist id="agent-model-names">{#each new Set(Object.values(selected?.models ?? {})) as name}<option value={name}></option>{/each}</datalist>
        {#if selected?.reasoning === false}
          <small class="muted">{words.harnessReasoning}</small>
        {:else}
          <label class="field">{words.agentReasoning}
            <select bind:value={effort}>
              {#each Object.entries(efforts) as [value, label]}<option {value}>{label}</option>{/each}
              <option value="custom">{words.reasoningCustom}</option>
            </select>
          </label>
        {/if}
      </div>
      {#if effort === 'custom' && selected?.reasoning !== false}
        <label class="field">{words.reasoningCustom}<input bind:value={custom} maxlength="40" required /></label>
      {/if}
      {#if editError}<p class="small overflow" role="alert">{editError}</p>{/if}
      <div class="modal-footer"><Button type="submit" tone="primary" disabled={saving || !selected}>{words.save}</Button></div>
    </form>
  </Modal>
{/if}

{#if remove}
  <Modal title={words.deleteItem} label={words.close} close={() => { remove = undefined }}>
    <div class="form"><p class="overflow">{remove.name}</p>
      <div class="modal-footer">
        <Button onclick={() => { remove = undefined }}>{words.cancel}</Button>
        <Button tone="primary" onclick={() => {
          const item = remove!
          remove = undefined
          void action(() => api.call('removeSummaryItem', { kind: 'agent', id: item.id }))
        }}>{words.deleteItem}</Button>
      </div>
    </div>
  </Modal>
{/if}

<style>
  .configuration { padding: 18px 20px; gap: 14px; }
  .config-row { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: flex-start;
    gap: 8px; padding: 12px 0; border-bottom: 1px solid var(--line); }
  .config-row > .stack { min-width: min(250px, 100%); max-width: 680px; flex: 1; gap: 5px; }
  .path-field { align-items: end; }
  .path-field label { flex: 1; }
</style>
