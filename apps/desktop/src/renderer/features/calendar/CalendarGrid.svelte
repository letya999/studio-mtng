<script lang="ts">
  import { onMount } from 'svelte'
  import { Calendar, type EventDisplayInfo, type EventInput } from 'fullcalendar'
  import dayGrid from 'fullcalendar/daygrid'
  import timeGrid from 'fullcalendar/timegrid'
  import list from 'fullcalendar/list'
  import classic from 'fullcalendar/themes/classic'
  import 'fullcalendar/skeleton.css'
  import 'fullcalendar/themes/classic/theme.css'
  import 'fullcalendar/themes/classic/palette.css'
  import russian from 'fullcalendar/locales/ru'
  import type { Job, Locale, Meeting } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import { dayKey, meetingTime } from '../../shared/dates'

  let { events, jobs, locale, words, view, date, changed, select, timeZone = 'local', zones = {} }: {
    events: Meeting[]; jobs: Job[]; locale: Locale; words: Words; view: string; date: Date
    changed: (title: string, date: Date, start: string, end: string) => void
    select: (event: Meeting) => void
    timeZone?: string
    zones?: Record<string, string>
  } = $props()
  let host: HTMLDivElement
  let widget = $state.raw<Calendar>()
  let lastInputs = ''

  function content(arg: EventDisplayInfo) {
    const wrap = document.createElement('div')
    wrap.className = 'event-cell'
    const meeting = arg.event.extendedProps.meeting as Meeting
    wrap.dataset.log = meeting.local_job_id ? 'calendar.local_recording' : 'calendar.meeting'
    const hasText = Boolean(arg.event.extendedProps.hasText)
    const tint = /^#[\da-f]{6}$/i.test(meeting.color) ? meeting.color : '#4667ab'
    wrap.style.setProperty('--event-color', tint)
    const title = document.createElement('div')
    title.className = 'event-title'
    title.textContent = meeting.title || words.noMeeting
    wrap.append(title)
    if (!meeting.all_day) {
      const clock = document.createElement('div')
      clock.className = 'event-clock'
      clock.textContent = arg.event.extendedProps.clock as string
      wrap.append(clock)
    }
    if (meeting.meeting_url) {
      const call = document.createElement('span')
      call.className = 'event-call'
      call.textContent = words.callLink
      wrap.append(call)
    }
    if (hasText) {
      const mark = document.createElement('span')
      mark.className = 'event-transcript'
      mark.title = words.transcript
      mark.setAttribute('aria-label', words.transcript)
      wrap.append(mark)
    }
    return { domNodes: [wrap] }
  }

  onMount(() => {
    const calendar: Calendar = new Calendar(host, {
      plugins: [dayGrid, timeGrid, list, classic],
      locales: [russian], locale, timeZone, initialView: view, initialDate: dayKey(date),
      headerToolbar: false, firstDay: 1, height: '100%', nowIndicator: true,
      allDayText: words.allDay,
      scrollTime: '08:00:00',
      slotEventOverlap: false, eventMinHeight: 36, weekends: true, dayMaxEvents: true,
      slotHeaderFormat: { hour: '2-digit', minute: '2-digit', hour12: false },
      eventTimeFormat: { hour: '2-digit', minute: '2-digit', hour12: false },
      dayHeaderFormat: { weekday: 'short', day: 'numeric' },
      eventInteractive: true, eventContent: content,
      eventClick: (info) => select(info.event.extendedProps.meeting as Meeting),
      datesSet: (info): void => changed(info.view.title, info.view.calendar.getDate(), info.startStr, info.endStr),
    })
    calendar.render()
    widget = calendar
    return () => calendar.destroy()
  })

  $effect(() => {
    const calendar = widget
    if (!calendar) return
    calendar.batchRendering(() => {
      if (calendar.getOption('timeZone') !== timeZone) calendar.setOption('timeZone', timeZone)
      if (calendar.getOption('locale') !== locale) calendar.setOption('locale', locale)
      if (calendar.getOption('allDayText') !== words.allDay) calendar.setOption('allDayText', words.allDay)
      const key = dayKey(date)
      if (calendar.view.type !== view) calendar.changeView(view, key)
      else if (dayKey(calendar.getDate(), timeZone) !== key) calendar.gotoDate(key)
    })
  })
  $effect(() => {
    if (!widget) return
    const ready = jobs.filter((job) => job.result && ['ready', 'review'].includes(job.state))
    const linked = new Set(ready.map((job) => job.event_key ?? 'local:' + job.id))
    const inputs: EventInput[] = events.map((event) => ({
      id: event.id, title: event.title, start: event.start_date ?? event.start,
      end: event.end_date ?? event.end, allDay: event.all_day,
      color: 'transparent', extendedProps: { meeting: event, hasText: linked.has(event.id),
        clock: event.all_day ? '' : meetingTime(event.start, event.end, zones[event.account + '/' + event.calendar] ?? timeZone) },
    }))
    const signature = JSON.stringify(inputs)
    if (signature !== lastInputs) {
      lastInputs = signature
      widget.setOption('events', inputs)
    }
  })
</script>

<div class="calendar-host" bind:this={host}></div>

<style>
  .calendar-host { width: 100%; min-height: 0; height: 100%; }
  .calendar-host :global(.fc) {
    --fc-classic-bg: var(--surface);
    --fc-classic-fg: var(--ink);
    --fc-classic-border: var(--line);
    --fc-classic-today: var(--accent-soft);
    --fc-classic-event: transparent;
    --fc-classic-event-contrast: var(--ink);
    --fc-border-color: var(--line);
    --fc-page-bg-color: var(--surface);
    --fc-neutral-bg-color: var(--soft);
    --fc-today-bg-color: color-mix(in srgb, var(--accent-soft) 48%, transparent);
    --fc-now-indicator-color: var(--danger);
    --fc-event-bg-color: transparent;
    --fc-event-border-color: transparent;
    --fc-event-text-color: var(--ink);
    --fc-list-event-hover-bg-color: var(--hover);
    font-size: 12px;
  }
  .calendar-host :global(.fc-col-header-cell) { height: 43px; vertical-align: middle; }
  .calendar-host :global(.fc-day-today) { background: color-mix(in srgb, var(--accent-soft) 46%, transparent); }
  .calendar-host :global(.fc-col-header-cell-cushion) { font-weight: 620; padding: 7px; text-transform: capitalize; }
  .calendar-host :global(.fc-timegrid-slot) { height: 29px; }
  .calendar-host :global(.fc-timegrid-slot-label), .calendar-host :global([data-time]) { color: var(--muted); font-variant-numeric: tabular-nums; }
  .calendar-host :global(.fc-timegrid-axis-cushion), .calendar-host :global(.fc-timegrid-slot-label-cushion) { padding: 3px 7px; }
  .calendar-host :global(.fc-timegrid-event), .calendar-host :global(div[role=button]:has(.event-cell)) { box-shadow: none; border: 0; border-radius: 5px; cursor: pointer; overflow: hidden; }
  .calendar-host :global(.fc-daygrid-event) { cursor: pointer; }
  .calendar-host :global(.fc-daygrid-event-dot) { border-color: var(--accent); }
  .calendar-host :global(.event-cell) {
    position: relative; height: 100%; min-width: 0; overflow: hidden; padding: 3px 7px;
    border: 1px solid color-mix(in srgb, var(--event-color) 52%, var(--surface));
    border-radius: 4px; color: var(--ink);
    background: color-mix(in srgb, var(--event-color) 23%, var(--surface));
  }
  .calendar-host :global(.event-cell:hover) { background: color-mix(in srgb, var(--event-color) 32%, var(--surface)); }
  .calendar-host :global(.event-title) { font-size: 11px; font-weight: 640; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .calendar-host :global(.event-clock) { font-size: 11px; font-variant-numeric: tabular-nums; color: color-mix(in srgb, var(--ink) 84%, var(--event-color)); white-space: nowrap; }
  .calendar-host :global(.event-call) { position: absolute; right: 4px; bottom: 2px; font-size: 9px; font-weight: 700; color: color-mix(in srgb, var(--event-color) 76%, var(--ink)); }
  .calendar-host :global(.event-transcript) { position: absolute; right: 6px; top: 5px; width: 6px; height: 6px; border: 1px solid var(--accent); border-radius: 50%; background: var(--accent); }
  .calendar-host :global(.event-cell:has(.event-transcript) .event-title) { padding-right: 9px; }
  .calendar-host :global(.fc-list-event-time) { display: none; }
  .calendar-host :global(.fc-list-event .event-cell) { height: auto; }
</style>
