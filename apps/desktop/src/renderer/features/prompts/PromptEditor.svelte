<script lang="ts">
  import { untrack } from 'svelte'
  import { Download, History, RotateCcw, Trash2 } from '@lucide/svelte'
  import type { Desktop, PromptVersion, SummaryPrompt } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import Button from '../../shared/ui/Button.svelte'
  import Markdown from '../../shared/ui/Markdown.svelte'
  import RichMarkdownEditor from '../../shared/ui/RichMarkdownEditor.svelte'
  import Modal from '../../shared/ui/Modal.svelte'

  let { prompt, words, api, changed, openLink, server = false }: {
    server?: boolean
    prompt: SummaryPrompt; words: Words; api: Pick<Desktop, 'call'>; changed: (id?: string) => Promise<void>
    openLink: (url: string) => void
  } = $props()
  let draft = $state(untrack(() => ({ ...prompt })))
  let baseline = $state(untrack(() => ({ name: prompt.name, body: prompt.body })))
  let editorRevision = $state(0)
  let versions = $state<PromptVersion[] | null>(null)
  let selectedVersion = $state(0)
  let deleting = $state(false)
  let pending = $state(false)
  let error = $state('')
  const revision = $derived(versions?.find((item) => item.version === selectedVersion))
  const stale = $derived(Boolean(prompt.id && (prompt.version ?? 0) > (draft.version ?? 0)))

  $effect(() => {
    if ((prompt.version ?? 0) > (draft.version ?? 0)
      && draft.body === baseline.body && draft.name === baseline.name) reload()
  })

  async function perform(fn: () => Promise<void>) {
    if (pending) return
    pending = true
    error = ''
    try { await fn() }
    catch (reason) { error = (reason as Error).message }
    finally { pending = false }
  }

  async function save(value: Pick<SummaryPrompt, 'name' | 'body'>) {
    const saved = await api.call<SummaryPrompt>('saveSummaryPrompt', {
      id: draft.id, version: draft.version, name: value.name, body: value.body,
    })
    draft = { ...saved }
    baseline = { name: saved.name, body: saved.body }
    versions = null
    editorRevision++
    await changed(saved.id)
  }

  function reload() {
    draft = { ...prompt }
    baseline = { name: prompt.name, body: prompt.body }
    versions = null
    error = ''
    editorRevision++
  }

  function history() {
    if (versions) { versions = null; return }
    void perform(async () => {
      versions = await api.call<PromptVersion[]>('promptHistory', { id: prompt.id })
      selectedVersion = versions[0]?.version ?? 0
    })
  }
</script>

<form class="stack editor" onsubmit={(event) => {
  event.preventDefault()
  void perform(() => save(draft))
}}>
  <label class="field">{words.agentName}<input bind:value={draft.name} required maxlength="120" /></label>

  {#if prompt.filename || prompt.version}
    <div class="row wrap spread">
      <span class="small muted mono">{prompt.filename} · {words.promptRevision} {prompt.version}</span>
      <div class="row wrap">
        <Button label={words.downloadPrompt} tone="icon" disabled={pending || Boolean(prompt.problem)}
          onclick={() => void perform(() => api.call('downloadPrompt', { id: prompt.id }))}><Download /></Button>
        <Button label={words.promptHistory} tone="icon" disabled={pending} onclick={history}><History /></Button>
        {#if !prompt.builtin}
          <Button label={words.deleteItem} tone="icon" onclick={() => { deleting = true }}><Trash2 /></Button>
        {/if}
      </div>
    </div>
  {/if}

  {#if stale}
    <div class="row wrap" role="status">
      <small>{words.promptChanged}</small><Button onclick={reload}>{words.reloadPrompts}</Button>
    </div>
  {/if}
  {#if prompt.problem}<p class="small overflow" role="alert">{prompt.problem}</p>{/if}

  {#if versions}
    <div class="stack revision">
      <label class="field">{words.promptHistory}
        <select bind:value={selectedVersion}>
          {#each versions as item (item.version)}
            <option value={item.version}>{words.promptRevision} {item.version} · {item.name} · {new Date(item.created_at).toLocaleString()}</option>
          {/each}
        </select>
      </label>
      {#if revision}
        <Markdown text={revision.body} {openLink} />
        {#if revision.version !== draft.version}
          <div class="row"><Button disabled={pending || stale}
            onclick={() => void perform(() => save(revision!))}><RotateCcw />{words.restorePrompt}</Button></div>
        {/if}
      {/if}
    </div>
  {:else}
    {#key editorRevision}
      <div class="prompt-body">
        <RichMarkdownEditor text={draft.body} label={words.promptText} {words} {openLink}
          changed={(body) => { draft.body = body }} />
      </div>
    {/key}
  {/if}

  {#if error}<p class="small overflow" role="alert">{error}</p>{/if}
  {#if !versions}
    <div class="row"><Button tone="primary" type="submit" disabled={pending || stale || !draft.body.trim() ||
      !draft.name.trim() || draft.body.length > 24000}>{words.save}</Button></div>
  {/if}
</form>

{#if deleting}
  <Modal title={words.deleteItem} label={words.close} close={() => { deleting = false }}>
    <div class="form">
      <p>{prompt.name}</p>
      <div class="modal-footer">
        <Button onclick={() => { deleting = false }}>{words.cancel}</Button>
        <Button tone="primary" disabled={pending} onclick={() => void perform(async () => {
          await api.call('removeSummaryItem', { kind: 'prompt', id: prompt.id, ...(server ? { version: prompt.version } : {}) })
          deleting = false
          await changed()
        })}>{words.deleteItem}</Button>
      </div>
    </div>
  </Modal>
{/if}

<style>
  .editor { min-width: 0; }
  .prompt-body { min-height: 300px; height: min(60vh, 640px); }
  .revision { padding: 12px; border: 1px solid var(--line); border-radius: 7px; }
</style>
