<script lang="ts">
  import { onMount } from 'svelte'
  import { Bot, FolderOpen, Pencil, Plus, RefreshCw, Star, Terminal, Trash2 } from '@lucide/svelte'
  import type { Desktop, Harness, SummaryAgent, SummarySettings } from '../../../shared/contracts'
  import { modelLabel, modelOptions, modelValue, reasoningLabel, reasoningOptions } from '../../../shared/agentLabels'
  import type { Words } from '../../../shared/i18n'
  import Button from '../../shared/ui/Button.svelte'
  import Modal from '../../shared/ui/Modal.svelte'

  let { api, words }: { api: Desktop; words: Words } = $props()
  const adapters: [Harness, string][] = [
    ['codex', 'Codex'], ['claude', 'Claude Code'], ['opencode', 'OpenCode'], ['pi', 'Pi'],
    ['omp', 'Oh My Pi'], ['grok', 'Grok Build'], ['agy', 'Antigravity'], ['devin', 'Devin CLI'], ['custom', ''],
  ]
  const efforts = $derived(reasoningOptions(words))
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

  async function action(fn?: () => Promise<unknown>) {
    message = ''
    try {
      await fn?.()
      config = await api.call<SummarySettings>('summarySettings')
    } catch (error) { message = (error as Error).message }
  }
  onMount(() => { void action() })

  function edit(kind: SummaryAgent['kind'], value?: SummaryAgent) {
    key = ''
    clearKey = false
    editError = ''
    argumentsText = value?.args?.join('\n') ?? ''
    agent = { ...(value ?? {
      id: '', name: '', kind, adapter: 'custom', executable: '', base_url: '', model: '', reasoning: '',
    }) }
    model = modelLabel(agent.model, agent.adapter)
    effort = Object.hasOwn(efforts, agent.reasoning) ? agent.reasoning : 'custom'
    custom = effort === 'custom' ? agent.reasoning : ''
  }

  async function chooseCli() {
    try {
      const path = await api.choose('agent')
      if (agent && path) agent.executable = path
    } catch (error) { editError = (error as Error).message }
  }

  async function save(event: SubmitEvent) {
    event.preventDefault()
    if (saving || !agent) return
    saving = true
    editError = ''
    try {
      await api.call('saveSummaryAgent', {
        ...agent, key, clear_key: clearKey, model: modelValue(model, agent.model, agent.adapter),
        reasoning: agent.adapter === 'devin' ? '' : effort === 'custom' ? custom : effort,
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
    <Button tone="primary" onclick={() => edit('api')}><Plus />{words.addApiAgent}</Button>
    <Button onclick={() => edit('cli')}><Terminal />{words.addCliAgent}</Button>
    <Button onclick={() => void action()}><RefreshCw />{words.detectAgents}</Button>
  </div>
  {#if message}<p class="small overflow" role="alert">{message}</p>{/if}
  {#each config?.agents ?? [] as item (item.id)}
    {@const active = item.id === config?.default_agent}
    <div class="config-row">
      <div class="stack">
        <div class="row wrap">{#if item.kind === 'cli'}<Terminal />{:else}<Bot />{/if}<strong>{item.name}</strong>
          {#if active}<span class="pill info">{words.currentDefault}</span>{/if}
          {#if item.detected}<span class="small muted">{words.detectedHere}</span>{/if}
        </div>
        <p class="small muted overflow">{[item.kind === 'cli' ? 'CLI' : 'API', modelLabel(item.model, item.adapter),
          item.reasoning ? reasoningLabel(item.reasoning, words) : ''].filter(Boolean).join(' · ')}</p>
        <p class="small muted overflow">{item.executable ?? item.base_url}</p>
      </div>
      <div class="row wrap">
        {#if !active}<Button onclick={() => void action(() => api.call('summaryDefault', { kind: 'agent', id: item.id }))}><Star />{words.setDefault}</Button>{/if}
        <Button tone="icon" label={words.editAgent} onclick={() => edit(item.kind, item)}><Pencil /></Button>
        {#if !item.detected}<Button tone="icon" label={words.deleteItem} onclick={() => { remove = item }}><Trash2 /></Button>{/if}
      </div>
    </div>
  {:else}
    {#if config}<p class="muted">{words.noAgents}</p>{/if}
  {/each}
</div>

{#if agent}
  <Modal title={agent.id ? words.editAgent : agent.kind === 'cli' ? words.addCliAgent : words.addApiAgent}
    label={words.close} close={() => { if (!saving) { agent = undefined; key = '' } }}>
    <form class="form" onsubmit={save}>
      <label class="field">{words.agentName}<input bind:value={agent.name} maxlength="120" required /></label>
      {#if agent.kind === 'cli'}
        <label class="field">{words.agentAdapter}
          <select bind:value={agent.adapter}>
            {#each adapters as [id, name]}<option value={id}>{name || words.agentCustom}</option>{/each}
          </select>
        </label>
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
        <datalist id="agent-model-names">{#each new Set(Object.values(modelOptions(agent.adapter))) as name}<option value={name}></option>{/each}</datalist>
        {#if agent.adapter === 'devin'}
          <small class="muted">{words.devinReasoning}</small>
        {:else}
          <label class="field">{words.agentReasoning}
            <select bind:value={effort}>
              {#each Object.entries(efforts) as [value, label]}<option {value}>{label}</option>{/each}
              <option value="custom">{words.reasoningCustom}</option>
            </select>
          </label>
        {/if}
      </div>
      {#if effort === 'custom' && agent.adapter !== 'devin'}
        <label class="field">{words.reasoningCustom}<input bind:value={custom} maxlength="40" required /></label>
      {/if}
      {#if editError}<p class="small overflow" role="alert">{editError}</p>{/if}
      <div class="modal-footer"><Button type="submit" tone="primary" disabled={saving}>{words.save}</Button></div>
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
