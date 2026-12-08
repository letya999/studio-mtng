<script lang="ts">
  import type { MeetingEntry } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import { clockText } from '../../shared/duration'
  import Button from '../../shared/ui/Button.svelte'

  let { entries, words, seek, showHeading = true }: {
    entries: MeetingEntry[]; words: Words; seek?: (offset: number) => void; showHeading?: boolean
  } = $props()
</script>

{#if entries.length}
  <div class="stack timeline" class:embedded={!showHeading}>
    {#if showHeading}<strong>{words.meetingMarkers}</strong>{/if}
    <ul>
      {#each entries as entry (entry.id)}
        <li class="row">
          {#if seek}<Button onclick={() => seek?.(entry.offset)}>{clockText(entry.offset)}</Button>
          {:else}<span class="mono timestamp">{clockText(entry.offset)}</span>{/if}
          <span>{entry.text || words.meetingMarker}</span>
        </li>
      {/each}
    </ul>
  </div>
{/if}

<style>
  .timeline { gap: 6px; }
  ul { list-style: none; max-block-size: 250px; overflow: auto; margin: 0; padding: 0; }
  .embedded ul { max-block-size: none; overflow: visible; }
  li { min-height: 31px; overflow-wrap: anywhere; }
  li span { white-space: pre-wrap; }
  li .timestamp { flex: none; align-self: start; white-space: nowrap; }
</style>
