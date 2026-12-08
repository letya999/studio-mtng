<script lang="ts">
  import { ChevronUp, GripHorizontal, X } from '@lucide/svelte'
  import type { Snippet } from 'svelte'
  import type { widgetGesture } from '../widgetGesture'
  import Button from './Button.svelte'

  let { children, expand, close, drag, dragLabel, expandLabel, closeLabel, dragging = false, showTools = false }: {
    children: Snippet; expand: () => void; close: () => void
    drag: ReturnType<typeof widgetGesture>['handlers']; dragLabel: string; expandLabel: string; closeLabel: string
    dragging?: boolean; showTools?: boolean
  } = $props()
</script>

<div class="compact-widget" class:dragging class:showTools>
  <div class="row compact-tools">
    <div class="grip" title={dragLabel} {...drag}><GripHorizontal size={14} /></div>
    <Button tone="icon" label={expandLabel} onclick={expand}><ChevronUp /></Button>
    <Button tone="icon" label={closeLabel} onclick={close}><X /></Button>
  </div>
  {@render children()}
</div>

<style>
  .compact-widget { position: relative; width: 100%; height: 100%; display: grid; place-items: end center; padding-block-end: 4px; }
  .compact-tools { position: absolute; top: 1px; left: 6px; right: 6px; height: 25px; gap: 1px; padding: 0 3px;
    background: var(--surface); border: 1px solid var(--line); border-radius: 8px; visibility: hidden; }
  .compact-widget:hover .compact-tools, .compact-widget:focus-within .compact-tools,
  .dragging .compact-tools, .showTools .compact-tools { visibility: visible; }
  .grip { display: grid; place-items: center; flex: 1; align-self: stretch; min-width: 16px; cursor: grab; touch-action: none; }
  .dragging .grip { cursor: grabbing; }
  .compact-tools :global(button) { width: 23px; min-width: 23px; height: 23px; min-height: 23px; }
</style>
