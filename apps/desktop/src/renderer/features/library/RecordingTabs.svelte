<script module lang="ts">
  export type RecordingTab = 'details' | 'transcript' | 'summary' | 'files'
</script>

<script lang="ts">
  import type { Words } from '../../../shared/i18n'
  let { id, active, select, words }: { id: string; active: RecordingTab; select: (tab: RecordingTab) => void; words: Words } = $props()
  const tabs: [RecordingTab, keyof Words][] = [
    ['details', 'meetingDetailsTab'], ['transcript', 'transcript'], ['summary', 'summaryTask'], ['files', 'libraryFiles'],
  ]
  let strip: HTMLDivElement

  function navigate(event: KeyboardEvent, index: number) {
    const offset = event.key === 'ArrowRight' ? 1 : event.key === 'ArrowLeft' ? -1 : 0
    const next = event.key === 'Home' ? 0 : event.key === 'End' ? tabs.length - 1
      : offset ? (index + offset + tabs.length) % tabs.length : -1
    if (next < 0) return
    event.preventDefault()
    select(tabs[next][0])
    strip.querySelectorAll('button')[next]?.focus()
  }
</script>

<div class="tabs" role="tablist" aria-label={words.libraryTabs} bind:this={strip}>
  {#each tabs as [tab, label], index (tab)}
    <button type="button" role="tab" id={id + '-tab-' + tab} aria-selected={active === tab}
      aria-controls={id + '-panel-' + tab} tabindex={active === tab ? 0 : -1}
      onclick={() => select(tab)} onkeydown={(event) => navigate(event, index)}>{words[label]}</button>
  {/each}
</div>

<style>
  .tabs { display: flex; flex-wrap: wrap; border-bottom: 1px solid var(--line); margin-bottom: 14px; }
  button { min-height: 38px; padding: 6px 13px; border: 0; border-bottom: 2px solid transparent; border-radius: 0;
    text-align: left; background: transparent; color: var(--muted); }
  button[aria-selected='true'] { color: var(--ink); border-bottom-color: var(--accent); font-weight: 640; }
  button:hover { color: var(--ink); background: var(--hover); }
</style>
