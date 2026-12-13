<script lang="ts">
  import type { Words } from '../../../shared/i18n'
  import type { CalendarSource } from './calendarSource'

  let { source, color, showAccount = false, words }: {
    source: CalendarSource; color?: string; showAccount?: boolean; words: Words
  } = $props()

  const name = $derived(source.calendar || source.account || source.provider)
  const details = $derived([...new Set([source.provider, showAccount ? source.account : '']
    .filter((part) => part && part !== name))].join(' · '))
</script>

{#if name}
  <div class="meeting-source" role="group" aria-label={words.calendarEventSource}
    title={!showAccount && source.account !== name ? source.account || undefined : undefined}>
    {#if color && /^#[\da-f]{6}$/i.test(color)}<span class="dot" style:background={color} aria-hidden="true"></span>{/if}
    <span><strong>{name}</strong>{details ? ' · ' + details : ''}</span>
  </div>
{/if}

<style>
  .meeting-source { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 9px;
    color: var(--muted); font-size: 12px; overflow-wrap: anywhere; }
  strong { color: var(--ink); }
  .dot { width: 7px; height: 7px; flex: none; border-radius: 50%; }
</style>
