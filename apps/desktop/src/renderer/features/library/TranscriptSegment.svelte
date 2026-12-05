<script lang="ts">
  import { Pause, Pencil, Play } from '@lucide/svelte'
  import type { Segment } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import { clockText } from '../../shared/duration'
  import Button from '../../shared/ui/Button.svelte'
  import SpeakerPicker from './SpeakerPicker.svelte'
  import type { SpeakerChoice, SpeakerOption } from './speakerChoices'

  let { line, words, label, options = [], active = false, playing = false, canPlay, editable,
    showSpeaker = true, matching = false, play, saveText, assign }: {
    line: Segment; words: Words; label: string; options?: SpeakerOption[]
    active?: boolean; playing?: boolean; canPlay: boolean; editable: boolean; showSpeaker?: boolean; matching?: boolean
    play: () => void; saveText: (text: string) => Promise<void>; assign: (choice: SpeakerChoice) => Promise<void>
  } = $props()
  let editing = $state(false)
  let draft = $state('')
  let busy = $state(false)
  let error = $state('')
  let expanded = $state(false)
  let clipped = $state(false)
  let preview = $state<HTMLParagraphElement>()
  const full = $derived(expanded || matching)

  $effect(() => {
    const node = preview
    if (!node || !line.text) return
    const measure = () => { clipped = node.scrollHeight > node.clientHeight + 1 }
    const observer = new ResizeObserver(measure)
    observer.observe(node)
    measure()
    return () => observer.disconnect()
  })

  async function submit() {
    if (busy || !draft.trim()) return
    busy = true
    error = ''
    try { await saveText(draft); editing = false }
    catch (reason) { error = reason instanceof Error ? reason.message : String(reason) }
    finally { busy = false }
  }
</script>

<div class="segment" class:active class:with-speaker={showSpeaker} data-log="transcript.segment">
  <div class="row timecode">
    <Button tone="icon" disabled={!canPlay} label={(playing ? words.pauseAudio : words.playChunk) + ' · ' + clockText(line.start)}
      onclick={play}>{#if playing}<Pause />{:else}<Play />{/if}</Button>
    <span class="mono" title={line.timecode}>{clockText(line.start)}–{clockText(line.end)}</span>
  </div>
  {#if showSpeaker}
    <div class="speaker">
      {#if editable}
        <SpeakerPicker {words} {label} scope={words.onlyThisChunk + ' · ' + clockText(line.start)}
          {options} choose={assign} pill />
      {:else}<span>{label}</span>{/if}
    </div>
  {/if}
  {#if editing}
    <form class="editor" onsubmit={(event) => { event.preventDefault(); void submit() }}>
      <textarea aria-label={words.editTranscriptText} maxlength="16000" rows="3" bind:value={draft}></textarea>
      <div class="row">
        <Button type="submit" tone="primary" disabled={busy || !draft.trim()}>{words.save}</Button>
        <Button disabled={busy} onclick={() => { editing = false; error = '' }}>{words.cancel}</Button>
      </div>
      {#if error}<p class="small" role="alert">{error}</p>{/if}
    </form>
  {:else}
    <div class="utterance">
      <p bind:this={preview} class="preview" class:measuring={full} aria-hidden={full}>{line.text}</p>
      {#if full}<p>{line.text}</p>{/if}
      {#if clipped && !matching}
        <button type="button" class="text-link" aria-expanded={expanded}
          onclick={() => { expanded = !expanded }}>{expanded ? words.collapseChunk : words.expandChunk}</button>
      {/if}
    </div>
    {#if editable}<Button tone="icon" label={words.editTranscriptText} onclick={() => {
      draft = line.text; error = ''; editing = true
    }}><Pencil /></Button>{/if}
  {/if}
</div>

<style>
  .segment { display: grid; grid-template-columns: minmax(115px, max-content) minmax(0, 1fr) auto; gap: 8px; align-items: start;
    padding: 4px 5px; border-bottom: 1px solid var(--line); min-height: 35px; }
  .segment.with-speaker { grid-template-columns: minmax(115px, max-content) minmax(84px, 130px) minmax(0, 1fr) auto; }
  .segment.active { background: var(--accent-soft); border-radius: 5px; }
  .timecode { color: var(--muted); font-size: 11px; gap: 5px; font-variant-numeric: tabular-nums; white-space: nowrap; }
  .segment :global(.button.icon) { min-height: 26px; width: 26px; padding: 4px; }
  .segment :global(.button.icon svg) { width: 13px; height: 13px; }
  .speaker { min-width: 0; }
  .utterance { position: relative; min-width: 0; padding: 3px 0; }
  .utterance p { margin: 0; font-size: 13px; line-height: 20px; overflow-wrap: anywhere; white-space: pre-wrap; }
  .preview { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 3; line-clamp: 3; overflow: hidden; }
  .preview.measuring { position: absolute; visibility: hidden; width: 100%; }
  .editor { grid-column: 2 / -1; display: grid; gap: 5px; }
  .with-speaker .editor { grid-column: 3 / -1; }
  textarea { width: 100%; resize: vertical; }
  .text-link { min-height: 25px; padding: 0; border: 0; background: transparent; color: var(--accent); }
  @container (max-width: 480px) {
    .segment.with-speaker { grid-template-columns: minmax(115px, max-content) minmax(0, 1fr) auto; }
    .with-speaker .utterance, .with-speaker .editor { grid-column: 1 / -1; grid-row: 2; }
    .with-speaker > :global(.button) { grid-column: 3; grid-row: 1; }
  }
</style>
