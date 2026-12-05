<script lang="ts">
  import type { TagColor } from '../../../shared/contracts'
  let { tag, color = 'gray', palette }: { tag: string; color?: TagColor; palette?: string } = $props()
</script>

{#if palette}
  <button type="button" class="tag-chip" data-color={color} popovertarget={palette} aria-haspopup="dialog">{tag}</button>
{:else}
  <span class="tag-chip" data-color={color}>{tag}</span>
{/if}

<style>
  .tag-chip {
    --tag-tint: #929aa9;
    display: inline-block; max-width: 100%; padding: 2px 7px; border-radius: 5px;
    border: 1px solid color-mix(in srgb, var(--tag-tint) 39%, var(--line)); color: var(--ink);
    background: color-mix(in srgb, var(--surface) 75%, var(--tag-tint));
    font-size: 11px; line-height: 1.4; overflow-wrap: anywhere;
  }
  [data-color='pink'] { --tag-tint: #cc8ca6; }
  [data-color='lilac'] { --tag-tint: #a68acc; }
  [data-color='blue'] { --tag-tint: #78a6df; }
  [data-color='sage'] { --tag-tint: #82b29a; }
  [data-color='sand'] { --tag-tint: #c6ab77; }
</style>
