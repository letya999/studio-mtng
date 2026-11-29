<script lang="ts">
  import { tick } from 'svelte'
  import { Bold, Heading, List, Table2 } from '@lucide/svelte'
  import type { Words } from '../../../shared/i18n'
  import Button from './Button.svelte'
  import Markdown from './Markdown.svelte'

  let { text = $bindable(), source = $bindable(false), rows = 12, words, openLink }: {
    text: string; source?: boolean; rows?: number; words: Words; openLink: (url: string) => void
  } = $props()
  let input = $state<HTMLTextAreaElement>()

  async function insert(prefix: string, suffix = '') {
    if (!input) return
    const start = input.selectionStart
    const end = input.selectionEnd
    const selected = text.slice(start, end)
    text = text.slice(0, start) + prefix + selected + suffix + text.slice(end)
    await tick()
    input?.focus()
    input?.setSelectionRange(start + prefix.length, end + prefix.length)
  }
</script>

<div class="stack">
  <div class="row wrap spread controls">
    <div class="row modes">
      <button type="button" aria-pressed={!source} onclick={() => { source = false }}>{words.markdownPreview}</button>
      <button type="button" aria-pressed={source} onclick={() => { source = true }}>{words.markdownSource}</button>
    </div>
    {#if source}
      <div class="row">
        <Button tone="icon" label={words.insertHeading} onclick={() => void insert('## ')}><Heading /></Button>
        <Button tone="icon" label={words.insertBold} onclick={() => void insert('**', '**')}><Bold /></Button>
        <Button tone="icon" label={words.insertList} onclick={() => void insert('- ')}><List /></Button>
        <Button tone="icon" label={words.insertTable} onclick={() => void insert('\n\n|   |   |\n| --- | --- |\n|   |   |\n')}><Table2 /></Button>
      </div>
    {/if}
  </div>
  {#if source}
    <textarea bind:this={input} bind:value={text} aria-label={words.promptText} maxlength="24000" {rows}></textarea>
  {:else}
    <div class="preview"><Markdown {text} {openLink} /></div>
  {/if}
</div>

<style>
  .controls { gap: 7px; }
  .modes { gap: 3px; padding: 3px; background: var(--soft); border: 1px solid var(--line); border-radius: 7px; }
  .modes button { background: transparent; border: 1px solid transparent; border-radius: 5px; padding: 4px 9px; font-size: 12px; }
  .modes button[aria-pressed="true"] { background: var(--surface); border-color: var(--line); font-weight: 650; }
  textarea { font-family: ui-monospace, Consolas, monospace; line-height: 1.55; width: 100%; }
  .preview { border: 1px solid var(--line); border-radius: 7px; padding: 12px; }
</style>
