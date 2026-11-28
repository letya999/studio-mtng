<script lang="ts">
  import { onMount } from 'svelte'
  import { Bot, FileText, FolderOpen, Pencil, Plus, RefreshCw, Star, Terminal, Trash2 } from '@lucide/svelte'
  import type { Desktop, Harness, SummaryAgent, SummaryPrompt, SummarySettings } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import Button from '../../shared/ui/Button.svelte'
  import Modal from '../../shared/ui/Modal.svelte'

  let { mode, api, words }: { mode: 'prompts' | 'aiAgents'; api: Desktop; words: Words } = $props()
  const adapters: [Harness, string][] = [
    ['codex', 'Codex'], ['claude', 'Claude Code'], ['opencode', 'OpenCode'], ['pi', 'Pi'],
    ['omp', 'Oh My Pi'], ['grok', 'Grok Build'], ['agy', 'Antigravity'], ['custom', ''],
  ]
  let config = $state<SummarySettings>()
  let prompt = $state<SummaryPrompt>()
  let agent = $state<SummaryAgent>()
  let remove = $state<{ kind: 'prompt' | 'agent'; id: string; name: string }>()
  let message = $state('')
  let editError = $state('')
  let saving = $state(false)
  let key = $state('')
  let clearKey = $state(false)
  let argumentsText = $state('')

  async function load() { config = await api.call<SummarySettings>('summarySettings') }
  async function action(fn: () => Promise<unknown>) {
    message = ''
    try { await fn(); await load() }
    catch (error) { message = (error as Error).message }
  }
  onMount(() => { void action(async () => {}) })

  function editPrompt(value: SummaryPrompt = { id: '', name: '', body: '' }) {
    editError = ''
    prompt = { ...value }
  }

  function editAgent(kind: SummaryAgent['kind'], value?: SummaryAgent) {
    key = ''
    clearKey = false
    editError = ''
    argumentsText = value?.args?.join('\n') ?? ''
    agent = { ...(value ?? {
      id: '', name: '', kind, adapter: 'custom', executable: '', base_url: '', model: '', reasoning: '',
    }) }
  }

  async function chooseCli() {
    try {
      const path = await api.choose('agent')
      if (agent && path) agent.executable = path
    } catch (error) { editError = (error as Error).message }
  }

  async function save(event: SubmitEvent) {
    event.preventDefault()
    if (saving) return
    saving = true
    editError = ''
    try {
      if (prompt) {
        const { id, name, body } = prompt
        await api.call('saveSummaryPrompt', { id, name, body })
        prompt = undefined
      } else if (agent) {
        await api.call('saveSummaryAgent', {
          ...agent, key, clear_key: clearKey, args: argumentsText.split('\n').map((arg) => arg.trim()).filter(Boolean),
        })
        key = ''
        agent = undefined
      }
      await action(async () => {})
    } catch (error) { editError = (error as Error).message }
    finally { saving = false }
  }
</script>

<div class="stack configuration">
  <div class="row wrap">
    {#if mode === 'prompts'}
      <Button tone="primary" onclick={() => editPrompt()}><Plus />{words.addPrompt}</Button>
    {:else}
      <Button tone="primary" onclick={() => editAgent('api')}><Plus />{words.addApiAgent}</Button>
      <Button onclick={() => editAgent('cli')}><Terminal />{words.addCliAgent}</Button>
      <Button onclick={() => void action(async () => {})}><RefreshCw />{words.detectAgents}</Button>
    {/if}
  </div>
  {#if message}<p class="small overflow" role="alert">{message}</p>{/if}
  {#if mode === 'prompts'}
    {#each config?.prompts ?? [] as item (item.id)}
      {@const active = item.id === config?.default_prompt}
      {@const name = item.builtin ? words.summaryHeading : item.name}
      <div class="config-row">
        <div class="stack">
          <div class="row wrap"><FileText /><strong>{name}</strong>
            {#if active}<span class="pill info">{words.currentDefault}</span>{/if}
            {#if item.builtin}<span class="small muted">{words.builtinPrompt}</span>{/if}
          </div>
          <p class="small muted preview">{item.body}</p>
        </div>
        <div class="row wrap">
          {#if !active}<Button label={words.setDefault} onclick={() => void action(() => api.call('summaryDefault', { kind: 'prompt', id: item.id }))}><Star />{words.setDefault}</Button>{/if}
          {#if !item.builtin}
            <Button tone="icon" label={words.editPrompt} onclick={() => editPrompt(item)}><Pencil /></Button>
            <Button tone="icon" label={words.deleteItem} onclick={() => { remove = { kind: 'prompt', id: item.id, name } }}><Trash2 /></Button>
          {/if}
        </div>
      </div>
    {/each}
  {:else}
    {#each config?.agents ?? [] as item (item.id)}
      {@const active = item.id === config?.default_agent}
      <div class="config-row">
        <div class="stack">
          <div class="row wrap">{#if item.kind === 'cli'}<Terminal />{:else}<Bot />{/if}<strong>{item.name}</strong>
            {#if active}<span class="pill info">{words.currentDefault}</span>{/if}
            {#if item.detected}<span class="small muted">{words.detectedHere}</span>{/if}
          </div>
          <p class="small muted overflow">{[item.kind === 'cli' ? 'CLI' : 'API', item.model, item.reasoning].filter(Boolean).join(' · ')}</p>
          <p class="small muted overflow">{item.executable ?? item.base_url}</p>
        </div>
        <div class="row wrap">
          {#if !active}<Button label={words.setDefault} onclick={() => void action(() => api.call('summaryDefault', { kind: 'agent', id: item.id }))}><Star />{words.setDefault}</Button>{/if}
          <Button tone="icon" label={words.editAgent} onclick={() => editAgent(item.kind, item)}><Pencil /></Button>
          {#if !item.detected}<Button tone="icon" label={words.deleteItem} onclick={() => { remove = { kind: 'agent', id: item.id, name: item.name } }}><Trash2 /></Button>{/if}
        </div>
      </div>
    {:else}
      {#if config}<p class="muted">{words.noAgents}</p>{/if}
    {/each}
  {/if}
</div>

{#if prompt || agent}
  <Modal title={prompt ? (prompt.id ? words.editPrompt : words.addPrompt) : agent?.id ? words.editAgent
    : agent?.kind === 'cli' ? words.addCliAgent : words.addApiAgent} label={words.close}
    close={() => { if (!saving) { prompt = undefined; agent = undefined; key = '' } }}>
    <form class="form" onsubmit={save}>
      {#if prompt}
        <label class="field">{words.agentName}<input bind:value={prompt.name} maxlength="120" required /></label>
        <label class="field">{words.promptText}<textarea bind:value={prompt.body} maxlength="24000" rows="8" required></textarea></label>
      {:else if agent}
        <label class="field">{words.agentName}<input bind:value={agent.name} maxlength="120" required /></label>
        {#if agent.kind === 'cli'}
          <label class="field">{words.agentAdapter}
            <select bind:value={agent.adapter}>
              {#each adapters as [id, name]}<option value={id}>{name || words.agentCustom}</option>{/each}
            </select>
          </label>
          <label class="field">{words.agentPath}
            <span class="path-field">
              <input bind:value={agent.executable} required />
              <Button tone="icon" label={words.agentPath} onclick={() => void chooseCli()}><FolderOpen /></Button>
            </span>
          </label>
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
          <label class="field">{words.agentModel}<input bind:value={agent.model} required={agent.kind === 'api'} maxlength="160" /></label>
          <label class="field">{words.agentReasoning}<input bind:value={agent.reasoning} maxlength="40" placeholder="medium" /></label>
        </div>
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
          void action(() => api.call('removeSummaryItem', { kind: item.kind, id: item.id }))
        }}>{words.deleteItem}</Button>
      </div>
    </div>
  </Modal>
{/if}

<style>
  .configuration { padding: 18px 20px; gap: 14px; }
  .config-row { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: flex-start; gap: 8px; padding: 12px 0; border-bottom: 1px solid var(--line); }
  .config-row > .stack { min-width: min(250px, 100%); max-width: 680px; flex: 1; gap: 5px; }
  .preview { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; line-clamp: 2; overflow: hidden; overflow-wrap: anywhere; }
  .path-field { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 6px; }
</style>
