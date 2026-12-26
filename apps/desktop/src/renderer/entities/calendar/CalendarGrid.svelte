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
  import { dayKey, meetingTime, time } from '../../shared/dates'
  import { calendarOverlaps, type CalendarOverlap } from './calendarOverlaps'
  import CalendarOverlapList from './CalendarOverlapList.svelte'

  let { events, jobs, locale, words, view, date, changed, select, timeZone = 'local', initialScroll = '09:00:00', zones = {}, sourceLabels = {} }: {
    events: Meeting[]; jobs: Job[]; locale: Locale; words: Words; view: string; date: Date
    changed: (title: string, date: Date, start: string, end: string) => void
    select: (event: Meeting) => void
    initialScroll?: string; timeZone?: string
    zones?: Record<string, string>
    sourceLabels?: Record<string, string>
  } = $props()
  let host: HTMLDivElement
  let widget = $state.raw<Calendar>()
  let lastInputs = ''
  let opened = $state.raw<{ group: CalendarOverlap; anchor: HTMLElement }>()
  let rangeStart = $state('')
  let rangeEnd = $state('')
  const plural = $derived(new Intl.PluralRules(locale))
  const showAllDay = $derived(events.some((event) => event.all_day &&
    (event.start_date ?? event.start.slice(0, 10)) < rangeEnd &&
    (event.end_date ?? event.end.slice(0, 10)) > rangeStart))

  function overlapTitle(count: number) {
    const form = plural.select(count)
    return count + ' ' + (form === 'one' ? words.meetingCountOne
      : form === 'few' ? words.meetingCountFew : words.meetingCountMany)
  }

  function content(arg: EventDisplayInfo) {
    const overlap = arg.event.extendedProps.overlap as CalendarOverlap | undefined
    if (overlap) {
      const card = document.createElement('div')
      card.className = 'overlap-cell'
      const title = document.createElement('strong')
      title.textContent = arg.event.title
      const clock = document.createElement('span')
      clock.textContent = time(new Date(overlap.start), locale, timeZone) + '–'
        + time(new Date(overlap.end), locale, timeZone)
      card.append(title, clock)
      const duration = overlap.end - overlap.start
      for (const event of overlap.meetings.slice(0, 5)) {
        const lane = document.createElement('i')
        const marker = document.createElement('b')
        marker.style.marginLeft = (Date.parse(event.start) - overlap.start) / duration * 100 + '%'
        marker.style.width = (Date.parse(event.end) - Date.parse(event.start)) / duration * 100 + '%'
        marker.style.background = /^#[\da-f]{6}$/i.test(event.color) ? event.color : 'var(--accent)'
        lane.append(marker)
        card.append(lane)
      }
      return { domNodes: [card] }
    }
    const wrap = document.createElement('div')
    wrap.className = arg.view.type === 'dayGridMonth' ? 'event-cell compact' : 'event-cell'
    const meeting = arg.event.extendedProps.meeting as Meeting
    const source = arg.event.extendedProps.source as string | undefined
    wrap.dataset.log = meeting.local_job_id ? 'calendar.local_recording' : 'calendar.meeting'
    const hasText = Boolean(arg.event.extendedProps.hasText)
    const tint = /^#[\da-f]{6}$/i.test(meeting.color) ? meeting.color : '#4667ab'
    wrap.style.setProperty('--event-color', tint)
    const title = document.createElement('div')
    title.className = 'event-title'
    title.textContent = meeting.title || words.noMeeting
    if (source) wrap.title = title.textContent + '\n' + source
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
      call.title = words.callLink
      call.setAttribute('aria-label', words.callLink)
      const namespace = 'http://www.w3.org/2000/svg'
      const icon = document.createElementNS(namespace, 'svg')
      icon.setAttribute('viewBox', '0 0 24 24')
      icon.setAttribute('aria-hidden', 'true')
      const arrow = document.createElementNS(namespace, 'path')
      arrow.setAttribute('d', 'M10 6h8v8M18 6 6 18')
      icon.append(arrow)
      call.append(icon)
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
      scrollTime: initialScroll, slotMinHeight: 37,
      slotEventOverlap: false, eventMinHeight: 36, weekends: true, dayMaxEvents: true,
      slotHeaderFormat: { hour: '2-digit', minute: '2-digit', hour12: false },
      eventTimeFormat: { hour: '2-digit', minute: '2-digit', hour12: false },
      dayHeaderFormat: { weekday: 'short', day: 'numeric' },
      dayHeaderContent: (info) => {
        if (info.view.type === 'dayGridMonth') return info.weekdayText
        if (info.view.type !== 'timeGridWeek') return info.text
        const header = document.createElement('span')
        header.className = 'week-heading'
        const day = document.createElement('b')
        day.textContent = info.dayNumberText
        if (info.isToday) day.setAttribute('aria-current', 'date')
        header.append(info.weekdayText, day)
        return { domNodes: [header] }
      },
      eventInteractive: true, eventContent: content,
      eventClick: (info) => {
        const group = info.event.extendedProps.overlap as CalendarOverlap | undefined
        if (group) opened = { group, anchor: info.el }
        else select(info.event.extendedProps.meeting as Meeting)
      },
      datesSet: (info): void => {
        opened = undefined
        rangeStart = info.startStr.slice(0, 10)
        rangeEnd = info.endStr.slice(0, 10)
        changed(info.view.title, info.view.calendar.getDate(), info.startStr, info.endStr)
      },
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
      if (calendar.getOption('allDaySlot') !== showAllDay) calendar.setOption('allDaySlot', showAllDay)
      const key = dayKey(date)
      if (calendar.view.type !== view) calendar.changeView(view, key)
      else if (dayKey(calendar.getDate(), timeZone) !== key) calendar.gotoDate(key)
    })
  })
  $effect(() => {
    if (!widget) return
    const ready = jobs.filter((job) => job.result && ['ready', 'review'].includes(job.state))
    const linked = new Set(ready.map((job) => job.event_key ?? 'local:' + job.id))
    const { singles, overlaps } = view.startsWith('timeGrid')
      ? calendarOverlaps(events) : { singles: events, overlaps: [] }
    const inputs: EventInput[] = singles.map((event) => ({
      id: event.id, title: event.title, start: event.start_date ?? event.start,
      end: event.end_date ?? event.end, allDay: event.all_day,
      color: 'transparent', extendedProps: { meeting: event,
        source: sourceLabels[event.id],
        hasText: (event.copy_ids ?? [event.id]).some((id) => linked.has(id)),
        clock: event.all_day ? '' : meetingTime(event.start, event.end, zones[event.account + '/' + event.calendar] ?? timeZone) },
    }))
    for (const overlap of overlaps) {
      inputs.push({ id: overlap.id, title: overlapTitle(overlap.meetings.length),
        start: new Date(overlap.start).toISOString(), end: new Date(overlap.end).toISOString(),
        allDay: false, color: 'transparent', extendedProps: { overlap } })
    }
    const signature = JSON.stringify(inputs)
    if (signature !== lastInputs) {
      lastInputs = signature
      opened = undefined
      widget.setOption('events', inputs)
    }
  })
</script>

<div class="calendar-host" bind:this={host}></div>
{#if opened}
  {@const current = opened}
  {#key current}
    <CalendarOverlapList group={current.group} anchor={current.anchor} {words} {locale} zone={timeZone}
      close={() => { if (opened === current) opened = undefined }} {select} />
  {/key}
{/if}

<style>
  .calendar-host {
    width: 100%; min-height: 0; height: 100%;
    --fc-classic-background: var(--surface);
    --fc-classic-foreground: var(--ink);
    --fc-classic-muted-foreground: var(--muted);
    --fc-classic-faint: var(--soft);
    --fc-classic-border: var(--line);
    --fc-classic-strong-border: var(--line);
    --fc-classic-today: color-mix(in srgb, var(--accent-soft) 65%, var(--surface));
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
  .calendar-host :global(.week-heading) { display: inline-flex; gap: 9px; align-items: center; min-height: 49px;
    padding-block: 4px; color: var(--muted); text-transform: capitalize; }
  .calendar-host :global(.week-heading b) { display: grid; min-width: 26px; min-height: 26px; place-items: center;
    color: var(--ink); font-size: 14px; font-variant-numeric: tabular-nums; }
  .calendar-host :global(.week-heading b[aria-current]) { border-radius: 5px; color: var(--ground); background: var(--accent); }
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
  .calendar-host :global(.event-cell.compact) { height: auto; padding: 1px 4px; line-height: 15px; }
  .calendar-host :global(.compact .event-clock) { display: none; }
  .calendar-host :global(.event-cell:hover) { background: color-mix(in srgb, var(--event-color) 32%, var(--surface)); }
  .calendar-host :global(.overlap-cell) { position: relative; display: grid; gap: 2px; align-content: start; overflow: hidden; height: 100%; padding: 3px 6px;
    border: 1px solid var(--overlap-line); border-radius: 5px; color: var(--overlap-ink); background: var(--overlap-background); }
  .calendar-host :global(.overlap-cell::after) { position: absolute; top: 8px; right: 8px; width: 5px; height: 5px;
    border-top: 1px solid; border-right: 1px solid; transform: rotate(45deg); content: ''; }
  .calendar-host :global([aria-expanded='true'] .overlap-cell) { box-shadow: inset 0 0 0 1px var(--overlap-line); }
  .calendar-host :global(.overlap-cell strong) { padding-right: 9px; font-size: 11px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .calendar-host :global(.overlap-cell span) { font-size: 11px; }
  .calendar-host :global(.overlap-cell i) { display: block; height: 2px; background: color-mix(in srgb, var(--overlap-line) 35%, transparent); }
  .calendar-host :global(.overlap-cell b) { display: block; height: 100%; border-radius: 2px; }
  .calendar-host :global(.event-title) { font-size: 11px; font-weight: 640; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .calendar-host :global(.event-clock) { font-size: 11px; font-variant-numeric: tabular-nums; color: color-mix(in srgb, var(--ink) 84%, var(--event-color)); white-space: nowrap; }
  .calendar-host :global(.event-call) { position: absolute; right: 4px; top: 3px; color: var(--muted); }
  .calendar-host :global(.event-call svg) { display: block; width: 13px; height: 13px; fill: none; stroke: currentColor; stroke-width: 2; }
  .calendar-host :global(.event-transcript) { position: absolute; right: 6px; top: 5px; width: 6px; height: 6px; border: 1px solid var(--accent); border-radius: 50%; background: var(--accent); }
  .calendar-host :global(.event-cell:has(.event-transcript) .event-title) { padding-right: 9px; }
  .calendar-host :global(.event-cell:has(.event-call) .event-title) { padding-right: 13px; }
  .calendar-host :global(.event-cell:has(.event-call) .event-transcript) { right: 19px; }
  .calendar-host :global(.event-cell:has(.event-call):has(.event-transcript) .event-title) { padding-right: 22px; }
  .calendar-host :global(.fc-list-event-time) { display: none; }
  .calendar-host :global(.fc-list-event .event-cell) { height: auto; }
</style>
