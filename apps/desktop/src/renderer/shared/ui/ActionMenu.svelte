<script lang="ts">
  import { ChevronDown, Ellipsis } from '@lucide/svelte'
  import type { Snippet } from 'svelte'

  let { id, label, children, log = 'recording.actions', text = false }: {
    id: string; label: string; children: Snippet; log?: string; text?: boolean
  } = $props()
  let trigger: HTMLButtonElement
  let menu: HTMLDivElement

  function keys(event: KeyboardEvent) {
    if (event.key === 'Tab') { menu.hidePopover(); return }
    const items = [...menu.querySelectorAll<HTMLButtonElement>('button[role="menuitem"]:not(:disabled)')]
    if (!items.length) return
    const current = items.indexOf(document.activeElement as HTMLButtonElement)
    const last = items.length - 1
    let next: number
    switch (event.key) {
      case 'ArrowDown': next = current === last ? 0 : current + 1; break
      case 'ArrowUp': next = current <= 0 ? last : current - 1; break
      case 'Home': next = 0; break
      case 'End': next = last; break
      default: return
    }
    event.preventDefault()
    items[next].focus()
  }
</script>

<button bind:this={trigger} type="button" class="button trigger" class:icon={!text}
  title={label} aria-label={label} data-log={log} aria-haspopup="menu" popovertarget={id}
  onkeydown={(event) => {
    if (event.key === 'ArrowDown') { event.preventDefault(); trigger.click() }
  }}>{#if text}{label}<ChevronDown />{:else}<Ellipsis />{/if}</button>
<div bind:this={menu} {id} popover="auto" role="menu" tabindex="-1" aria-label={label}
  ontoggle={(event) => {
    if (event.newState === 'open') menu.querySelector<HTMLButtonElement>('button:not(:disabled)')?.focus()
  }}
  onkeydown={keys}
  onclick={(event) => {
    if (event.target instanceof Element && event.target.closest('button[role="menuitem"]')) {
      menu.hidePopover()
      trigger.focus()
    }
  }}>
  {@render children()}
</div>

<style>
  .trigger:has(+div:popover-open) { background: var(--hover); }
  div {
    position: fixed; position-area: bottom span-left; position-try-fallbacks: flip-block, flip-inline;
    position-visibility: anchors-visible; justify-self: end; inset: auto; margin: 4px 0;
    inline-size: max-content; min-inline-size: 182px; max-inline-size: min(280px, 95vw);
    padding: 4px; border: 1px solid var(--line-strong); border-radius: 8px; color: var(--ink);
    background: var(--surface); box-shadow: 0 8px 22px #08182826;
  }
  div:popover-open { display: grid; }
  div :global(button) { display: flex; align-items: center; gap: 8px; min-height: 31px;
    padding: 5px 8px; border: none; border-radius: 4px; background: transparent; font-size: 12px; text-align: left; }
  div :global(button:is(:hover, :focus-visible)) { background: var(--hover); }
  div :global(button svg) { width: 14px; height: 14px; flex: none; }
  div :global(hr) { width: auto; align-self: stretch; border: none; border-top: 1px solid var(--line); margin: 4px 3px; }
</style>
