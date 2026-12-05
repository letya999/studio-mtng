<script lang="ts">
  import { onMount } from 'svelte'
  import { ChevronRight, X } from '@lucide/svelte'
  import type { Locale, Meeting } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import { time } from '../../shared/dates'
  import Button from '../../shared/ui/Button.svelte'
  import type { CalendarOverlap } from './calendarOverlaps'

  let { group, anchor, words, locale, zone, close, select }: {
    group: CalendarOverlap; anchor?: HTMLElement; words: Words; locale: Locale; zone: string
    close: () => void; select: (meeting: Meeting) => void
  } = $props()
  let panel: HTMLDivElement

  onMount(() => {
    panel.showPopover()
    anchor?.setAttribute('aria-expanded', 'true')
    const rect = anchor?.getBoundingClientRect()
    const { offsetWidth: width, offsetHeight: height } = panel
    const x = rect ? (rect.right + width + 10 <= window.innerWidth - 8 ? rect.right + 8 : rect.left - width - 8) : 12
    panel.style.left = Math.max(8, Math.min(x, window.innerWidth - width - 8)) + 'px'
    panel.style.top = Math.max(8, Math.min(rect?.top ?? 12, window.innerHeight - height - 8)) + 'px'
    return () => {
      anchor?.removeAttribute('aria-expanded')
      if (panel.matches(':popover-open')) panel.hidePopover()
    }
  })
</script>

<div popover="auto" bind:this={panel} role="region" aria-label={words.overlappingMeetings}
  ontoggle={(event) => { if (event.newState === 'closed') close() }}>
  <header>
    <div>
      <h3>{words.overlappingMeetings} · {group.meetings.length}</h3>
      {#if group.sharedStart < group.sharedEnd}
        <p>{words.overlapSharedTime} <strong>{time(new Date(group.sharedStart), locale, zone)}–{time(new Date(group.sharedEnd), locale, zone)}</strong></p>
      {/if}
    </div>
    <Button tone="icon" label={words.close} onclick={() => panel.hidePopover()}><X /></Button>
  </header>
  <div class="meetings">
    {#each group.meetings as meeting (meeting.id)}
      <button type="button" onclick={() => { panel.hidePopover(); select(meeting) }}>
        <span class="dot" style:--event-color={/^#[\da-f]{6}$/i.test(meeting.color) ? meeting.color : 'var(--accent)'}></span>
        <span><strong>{meeting.title || words.noMeeting}</strong>
          <small>{time(meeting.start, locale, zone)}–{time(meeting.end, locale, zone)} · {meeting.calendar_name}</small></span>
        <ChevronRight />
      </button>
    {/each}
  </div>
</div>

<style>
  [popover] { position: fixed; inset: auto; width: min(318px, calc(100vw - 16px)); max-height: calc(100vh - 16px);
    padding: 0; margin: 0; border: 1px solid var(--line-strong); border-radius: 8px; background: var(--surface);
    color: var(--ink); box-shadow: 0 8px 20px #10182733; overflow: auto; }
  header { display: flex; align-items: flex-start; justify-content: space-between; gap: 7px; padding: 9px 10px; border-bottom: 1px solid var(--line); }
  header p { margin-top: 4px; color: var(--muted); font-size: 12px; }
  header p strong { color: var(--overlap-ink); }
  header :global(.button) { width: 26px; min-height: 25px; }
  .meetings { padding: 3px 5px; }
  .meetings button { display: grid; grid-template-columns: 8px minmax(0, 1fr) 15px; gap: 8px; align-items: center; width: 100%; padding: 7px 5px; border: 0; border-bottom: 1px solid var(--line); background: transparent; text-align: left; }
  .meetings button:last-child { border-bottom: 0; }
  .meetings button:hover { background: var(--hover); }
  .meetings strong { overflow-wrap: anywhere; }
  small { display: block; color: var(--muted); margin-top: 3px; }
  .dot { width: 7px; height: 7px; border-radius: 50%; background: var(--event-color); }
</style>
