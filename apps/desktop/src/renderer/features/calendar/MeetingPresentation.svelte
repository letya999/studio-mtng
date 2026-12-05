<script lang="ts">
  import type { Snippet } from 'svelte'
  import type { Words } from '../../../shared/i18n'

  let { mode, title, words, close, children }: {
    mode: 'side' | 'dialog'; title: string; words: Words; close: () => void; children: Snippet
  } = $props()
  let element = $state<HTMLDialogElement>()
  $effect(() => {
    const panel = element
    if (!panel) return
    if (panel.open) panel.close()
    if (mode === 'dialog') panel.showModal()
    else panel.show()
  })
</script>

<dialog bind:this={element} class:side={mode === 'side'} class="meeting-presentation"
  role={mode === 'side' ? 'complementary' : 'dialog'} aria-label={title || words.noMeeting}
  oncancel={(event) => { event.preventDefault(); close() }}>
  {@render children()}
</dialog>

<style>
  .meeting-presentation { width: min(827px, calc(100vw - 40px)); max-height: calc(100vh - 40px); padding: 22px 24px 18px; overflow: auto; }
  .meeting-presentation.side { position: relative; inset: auto; margin: 0; width: 100%; max-width: none; max-height: none; height: 100%; min-height: 0; min-width: 0; padding: 15px 13px; border: 0; border-left: 1px solid var(--line); border-radius: 0; box-shadow: none; }
  @media (max-width: 700px) { .meeting-presentation { padding: 15px; } }
</style>
