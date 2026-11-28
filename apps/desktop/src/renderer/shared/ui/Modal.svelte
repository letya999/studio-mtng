<script lang="ts">
  import { onMount } from 'svelte'
  import { X } from '@lucide/svelte'
  import type { Snippet } from 'svelte'
  import Button from './Button.svelte'
  let {
    title, close, label, children,
  }: { title: string; close: () => void; label: string; children: Snippet } = $props()
  let dialog: HTMLDialogElement
  onMount(() => dialog.showModal())
</script>

<dialog bind:this={dialog} aria-label={title} oncancel={(event) => { event.preventDefault(); close() }}>
  <div class="modal-top"><h2>{title}</h2><Button tone="icon" onclick={close} {label}><X /></Button></div>
  <div class="modal-body">{@render children()}</div>
</dialog>
