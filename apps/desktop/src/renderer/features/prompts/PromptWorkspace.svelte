<script lang="ts">
  import { onMount } from 'svelte'
  import { FolderInput, FolderOpen, Plus, RefreshCw, Star } from '@lucide/svelte'
  import type { Desktop, SummaryPrompt, SummarySettings } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import Button from '../../shared/ui/Button.svelte'
  import PromptEditor from './PromptEditor.svelte'

  let { api, words, server = false }: { server?: boolean; api: Pick<Desktop, 'call' | 'openLink'>; words: Words } = $props()
  const blank: SummaryPrompt = { id: '', name: '', body: '' }
  let settings = $state<SummarySettings>()
  let selection = $state('')
  let creating = $state(false)
  let error = $state('')
  let importing = $state(false)
  let imported = $state('')
  let request = 0
  const prompt = $derived(creating ? blank : settings?.prompts.find((item) => item.id === selection))

  async function load(id?: string) {
    const current = ++request
    const updated = await api.call<SummarySettings>('summarySettings')
    if (current !== request) return
    settings = updated
    if (id || !updated.prompts.some((item) => item.id === selection)) {
      selection = id || updated.default_prompt || updated.prompts[0]?.id || ''
    }
  }

  async function action(fn: () => Promise<void>) {
    error = ''
    try { await fn() }
    catch (reason) { error = (reason as Error).message }
  }

  async function importFolder() {
    if (importing) return
    importing = true
    imported = ''
    try {
      await action(async () => {
        const result = await api.call<{ imported: string[]; skipped: number; failed: number } | null>(
          'importPromptFolder',
        )
        if (!result) return
        imported = [words.importedPrompts.replace('{count}', String(result.imported.length)),
          result.skipped ? words.skippedPrompts.replace('{count}', String(result.skipped)) : '',
          result.failed ? words.failedPrompts.replace('{count}', String(result.failed)) : '',
        ].filter(Boolean).join(' · ')
        // Keep the current editor mounted when importing alongside an unsaved prompt.
        await load(creating || selection ? undefined : result.imported[0])
      })
    } finally { importing = false }
  }

  onMount(() => { void action(load) })
</script>

<svelte:window onfocus={() => void action(load)} />

<div class="stack workspace-prompts">
  <div class="row wrap">
    <Button tone="primary" onclick={() => { creating = true }}><Plus />{words.addPrompt}</Button>
    {#if !server}
    <Button disabled={importing} onclick={() => void importFolder()}><FolderInput />{words.importPromptFolder}</Button>
    <Button onclick={() => void action(() => api.call('openPromptDirectory'))}><FolderOpen />{words.openPromptsFolder}</Button>
    {/if}
    <Button label={words.reloadPrompts} tone="icon" onclick={() => void action(load)}><RefreshCw /></Button>
  </div>
  {#if error}<p class="small overflow" role="alert">{error}</p>{/if}
  {#if imported}<p class="small muted" role="status">{imported}</p>{/if}

  <div class="prompt-grid">
    <nav class="stack" aria-label={words.prompts}>
      {#each settings?.prompts ?? [] as item (item.id)}
        <button type="button" class="template" aria-current={!creating && selection === item.id ? 'true' : undefined}
          onclick={() => { selection = item.id; creating = false }}>
          <span>{item.builtin && item.name === 'Meeting summary' ? words.summaryHeading : item.name}</span>
          {#if settings?.default_prompt === item.id}<Star aria-label={words.currentDefault} />{/if}
        </button>
      {/each}
    </nav>

    <section class="stack">
      {#if prompt}
        {#if prompt.id && prompt.id !== settings?.default_prompt}
          <div class="row"><Button disabled={Boolean(prompt.problem)} onclick={() => void action(async () => {
            await api.call('summaryDefault', { kind: 'prompt', id: prompt.id })
            await load()
          })}><Star />{words.setDefault}</Button></div>
        {/if}
        {#key prompt.id}
          <PromptEditor {prompt} {words} {api} {server} changed={async (id) => {
            creating = false
            await load(id)
          }} openLink={(url) => void action(() => api.openLink(url))} />
        {/key}
      {:else if settings}
        <small class="muted">{words.promptEmpty}</small>
      {/if}
    </section>
  </div>
</div>

<style>
  .workspace-prompts { padding: 18px 20px; }
  .prompt-grid { display: grid; grid-template-columns: minmax(130px, 230px) minmax(0, 1fr); gap: 18px; }
  .prompt-grid > section { gap: 8px; }
  nav { gap: 3px; border-right: 1px solid var(--line); padding-right: 10px; }
  .template { display: flex; align-items: center; justify-content: space-between; gap: 8px; text-align: start;
    padding: 8px 10px; border: 0; border-radius: 6px; background: transparent; overflow-wrap: anywhere; }
  .template[aria-current="true"] { background: var(--accent-soft); font-weight: 650; }
  .template:hover { background: var(--hover); }
  .template :global(svg) { width: 14px; color: var(--accent); }
  @media (max-width: 760px) {
    .prompt-grid { grid-template-columns: 1fr; }
    nav { flex-direction: row; flex-wrap: wrap; border-right: 0; padding-right: 0; }
  }
</style>
