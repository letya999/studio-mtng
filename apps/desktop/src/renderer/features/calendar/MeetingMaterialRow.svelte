<script lang="ts">
  import { ChevronRight } from '@lucide/svelte'
  import type { Component } from 'svelte'

  let { icon: Icon, name, detail, action, activate, problem = false }: {
    icon: Component; name: string; detail?: string; action?: string; activate?: () => void; problem?: boolean
  } = $props()
</script>

{#snippet body()}
  <Icon />
  <span class="name"><strong>{name}</strong>{#if detail}<small class:problem>{detail}</small>{/if}</span>
  {#if action}<span class="action">{action}</span>{:else if activate}<ChevronRight />{/if}
{/snippet}

{#if activate}
  <button type="button" class="material" onclick={activate}>{@render body()}</button>
{:else}
  <div class="material">{@render body()}</div>
{/if}

<style>
  .material { width: 100%; min-height: 50px; display: grid; grid-template-columns: 17px minmax(0, 1fr) auto; align-items: center; gap: 8px; padding: 6px 9px; background: transparent; border: 0; border-bottom: 1px solid var(--line); text-align: left; }
  .material:last-child { border-bottom: 0; }
  button.material:hover, button.material:focus-visible { background: var(--hover); }
  .name { display: grid; gap: 2px; overflow-wrap: anywhere; }
  small { color: var(--muted); }
  small.problem { color: var(--danger); }
  .action { font-size: 12px; color: var(--accent); }
  .material :global(svg) { color: var(--muted); }
</style>
