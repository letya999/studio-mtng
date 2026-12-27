<script lang="ts">
  import type { ComponentProps, Snippet } from 'svelte'
  import { CalendarDays } from '@lucide/svelte'
  import type { Meeting } from '../../../shared/contracts'
  import CalendarGrid from '../../entities/calendar/CalendarGrid.svelte'
  import MeetingPresentation from './MeetingPresentation.svelte'

  let { meeting, mode, close, meetingBody, empty, ...grid }: ComponentProps<typeof CalendarGrid> & {
    meeting?: Meeting; mode: 'dialog' | 'side'; close: () => void
    meetingBody: Snippet<[Meeting]>; empty?: string
  } = $props()
</script>

<div class="calendar-frame" class:expanded={meeting && mode === 'side'}>
  <div class="grid-shell">
    <CalendarGrid {...grid} />
    {#if empty}<div class="calendar-empty"><CalendarDays /><span>{empty}</span></div>{/if}
  </div>
  {#if meeting}
    {#key meeting.id}
      <MeetingPresentation {mode} title={meeting.title} words={grid.words} {close}>
        {@render meetingBody(meeting)}
      </MeetingPresentation>
    {/key}
  {/if}
</div>

<style>
  .calendar-frame { margin: 0 17px 15px; flex: 1; min-height: 0; border-radius: 10px; border: 1px solid var(--line); background: var(--surface); overflow: hidden; display: grid; grid-template-columns: minmax(0,1fr); }
  .calendar-frame.expanded { grid-template-columns: minmax(0, 1fr) minmax(260px, 340px); }
  .grid-shell { position: relative; height: 100%; min-width: 0; min-height: 0; }
  .calendar-empty { pointer-events: none; position: absolute; top: 96px; left: 50%; transform: translateX(-50%); display: flex; align-items: center; gap: 7px; max-width: 90%; padding: 8px 11px; background: var(--surface); color: var(--muted); border: 1px solid var(--line); font-size: 12px; border-radius: 7px; }
  @media(max-width: 960px) {
    .calendar-frame.expanded { grid-template-columns: minmax(0, 1fr) 255px; }
  }
  @media(max-width: 760px) {
    .calendar-frame { margin: 0 9px 10px; }
    .calendar-frame.expanded { grid-template-columns: minmax(0, 1fr); }
    .expanded .grid-shell { display: none; }
  }
</style>
