<script lang="ts">
  import type { Snippet } from 'svelte'
  import { Check, Download, PanelLeftClose } from '@lucide/svelte'
  import type { Words } from '../../../shared/i18n'
  import Button from '../../shared/ui/Button.svelte'
  import RichMarkdownEditor from '../../shared/ui/RichMarkdownEditor.svelte'

  let { initial, words, save, download, openLink, collapse }: {
    initial: string; words: Words; save: (markdown: string) => Promise<unknown>
    download: () => Promise<unknown>; openLink: (url: string) => void; collapse: () => void
  } = $props()
  let draft = $state('')
  let saved = $state<string>()
  let touched = $state(false)
  let problem = $state('')
  let pending = $state<Promise<void>>()
  let exporting = $state(false)
  const text = $derived(touched ? draft : initial)

  async function write() {
    problem = ''
    try {
      while (text !== saved) {
        const value = text
        await save(value)
        saved = value
      }
    } catch {
      problem = words.meetingAgendaSaveError
      throw new Error(problem)
    }
  }

  function flush() {
    return pending ??= write().finally(() => { pending = undefined })
  }

  function changed(value: string) {
    touched = true
    draft = value
    void flush().catch(() => {})
  }

  async function exportDocument() {
    exporting = true
    try {
      await flush()
      await download()
    } catch {
      problem ||= words.meetingAgendaDownloadError
    } finally { exporting = false }
  }
</script>

<section class="agenda-pane" aria-label={words.meetingAgenda}>
  <header class="row spread">
    <div class="row">
      <Button tone="icon" label={words.hideMeetingAgenda} expanded={true} onclick={collapse}><PanelLeftClose /></Button>
      <h2>{words.meetingAgendaHeading}</h2>
    </div>
    <Button disabled={exporting} onclick={() => void exportDocument()}><Download />{words.downloadAgenda}</Button>
  </header>
  <RichMarkdownEditor {text} label={words.editAgenda} {words} {changed} {openLink} />
  <footer class="row">
    {#if problem}
      <span role="alert">{problem}</span><button type="button" class="text-link" onclick={() => void flush().catch(() => {})}>{words.retry}</button>
    {:else if pending}<span role="status">{words.meetingAgendaSaving}</span>
    {:else if saved !== undefined}<Check size={14} /><span role="status">{words.meetingAgendaSaved}</span>
    {/if}
  </footer>
</section>

<style>
  .agenda-pane { display: grid; grid-template-rows: auto minmax(0, 1fr) auto; width: 100%; height: 100%; min-width: 0; min-height: 0; }
  header { min-height: 50px; padding: 8px 14px 8px 8px; }
  header .row { gap: 4px; }
  header h2 { font-size: 16px; }
  header :global(button) { min-height: 29px; font-size: 12px; }
  footer { gap: 5px; padding: 4px 16px; min-height: 33px; border-top: 1px solid var(--line); color: var(--muted); font-size: 12px; }
  footer [role=alert] { color: var(--danger); }
</style>
