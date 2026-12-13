<script lang="ts">
  import { untrack } from 'svelte'
  import type { Account, Desktop, Meeting, WorkCalendar } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import Button from '../../shared/ui/Button.svelte'
  import Modal from '../../shared/ui/Modal.svelte'

  let { action, meeting, calendars, accounts, events, api, words, close, openSettings, saved }: {
    action: 'create' | 'copy' | 'update' | 'delete' | 'link'; meeting?: Meeting
    calendars: WorkCalendar[]; accounts: Account[]; events: Meeting[]
    api: Desktop; words: Words; close: () => void; saved: (event?: Meeting) => Promise<void>
    openSettings?: () => void
  } = $props()

  const operation = crypto.randomUUID()
  const dateValue = (value: string) => {
    const when = new Date(value)
    return new Date(when.getTime() - when.getTimezoneOffset() * 60_000).toISOString().slice(0, 16)
  }
  const titles = {
    create: 'createCalendarEvent', copy: 'copyCalendarEvent', update: 'editCalendarEvent',
    delete: 'deleteCalendarEvent', link: 'linkCalendarEvents',
  } as const
  const key = (item: Pick<WorkCalendar, 'account' | 'id'>) => JSON.stringify([item.account, item.id])
  const options = $derived(calendars.filter((item) => item.connected !== false && item.writable
    && (action !== 'copy' || item.account !== meeting?.account || item.id !== meeting?.calendar)))
  const noTarget = $derived((action === 'copy' || action === 'create') && !options.length)
  const related = $derived(events.filter((item) => !item.calendar_removed && item.id !== meeting?.id
    && (!meeting?.occurrence || item.occurrence !== meeting.occurrence)))
  let target = $state('')
  let link = $state('')
  let title = $state(untrack(() => meeting?.title ?? ''))
  let description = $state(untrack(() => meeting?.description ?? ''))
  let location = $state(untrack(() => meeting?.event_location ?? ''))
  let includeLink = $state(untrack(() => !!meeting?.meeting_url))
  let allDay = $state(untrack(() => !!meeting?.all_day))
  let start = $state(untrack(() => meeting?.start_date ?? dateValue(meeting?.start ?? new Date().toISOString())))
  let end = $state(untrack(() => meeting?.end_date
    ?? dateValue(meeting?.end ?? new Date(Date.now() + 3_600_000).toISOString())))
  let busy = $state(false)
  let issue = $state('')
  const selected = $derived(action === 'update' || action === 'delete'
    ? calendars.find((item) => item.account === meeting?.account && item.id === meeting.calendar)
    : options.find((item) => key(item) === target))

  function toggleDay(checked: boolean) {
    allDay = checked
    start = checked ? start.slice(0, 10) : start + 'T09:00'
    end = checked ? end.slice(0, 10) : end + 'T10:00'
    if (checked && end <= start) end = new Date(Date.parse(start) + 86_400_000).toISOString().slice(0, 10)
  }

  async function submit() {
    if (busy || (action === 'link' ? !link || !meeting : !selected)) return
    busy = true
    issue = ''
    try {
      if (action === 'link') {
        await api.call('calendarLink', { original: meeting!.id, copy: link })
        await saved()
      } else if (selected) {
        const fields = {
          action: action === 'copy' ? 'create' : action, account: selected.account, calendar: selected.id,
          id: action === 'update' || action === 'delete' ? meeting?.id : '', operation,
          original: action === 'copy' ? meeting?.id : '',
        }
        if (action === 'delete') {
          await api.call('calendarWrite', fields)
          await saved()
        } else {
          const boundary = (value: string) => allDay ? { date: value }
            : { dateTime: new Date(value).toISOString() }
          const link = action === 'copy' ? meeting?.meeting_url : undefined
          const text = (value: string) => !includeLink && link ? value.replaceAll(link, '').trim() : value
          const place = includeLink && link && !location.includes(link)
            ? [location, link].filter(Boolean).join('\n') : text(location)
          const event = await api.call<Meeting>('calendarWrite', { ...fields, values: {
            summary: title.trim(),
            description: action === 'update' && description === meeting?.description
              ? meeting.description_html ?? description : text(description),
            location: place,
            start: boundary(start), end: boundary(end),
          } })
          await saved(event)
        }
      }
    } catch (error) { issue = error instanceof Error ? error.message : String(error) }
    finally { busy = false }
  }
</script>

<Modal title={words[titles[action]]} label={words.close} close={() => { if (!busy) close() }}>
  <form class="stack" onsubmit={(event) => { event.preventDefault(); void submit() }}>
    {#if noTarget}
      <p>{words.calendarNoWritableTarget}</p>
    {:else if action === 'link'}
      <label class="field">{words.chooseCalendarEvent}
        <select bind:value={link} required>
          <option value="">{words.chooseCalendarEvent}</option>
          {#each related as item (item.id)}
            <option value={item.id}>{item.title} · {item.calendar_name} · {dateValue(item.start).replace('T', ' ')}</option>
          {/each}
        </select>
      </label>
    {:else if action === 'delete'}
      <p>{meeting?.title}</p>
      <p>{words.deleteCalendarEventDetail}</p>
    {:else}
      {#if action !== 'update'}
        <label class="field">{words.calendars}
          <select bind:value={target} required>
            <option value="">{words.chooseCalendarTarget}</option>
            {#each options as item (key(item))}
              <option value={key(item)}>{item.name} · {accounts.find((row) => row.id === item.account)?.email ?? item.account}</option>
            {/each}
          </select>
        </label>
      {/if}
      <label class="field">{words.calendarEventTitle}<input bind:value={title} maxlength="500" required /></label>
      <label class="check"><input type="checkbox" checked={allDay}
        onchange={(event) => toggleDay(event.currentTarget.checked)} />{words.allDay}</label>
      <div class="form-grid">
        {#if allDay}
          <label class="field">{words.calendarEventStart}<input type="date" bind:value={start} required /></label>
          <label class="field">{words.calendarEventEnd}<input type="date" bind:value={end} required /></label>
        {:else}
          <label class="field">{words.calendarEventStart}<input type="datetime-local" bind:value={start} required /></label>
          <label class="field">{words.calendarEventEnd}<input type="datetime-local" bind:value={end} required /></label>
        {/if}
      </div>
      <label class="field">{words.calendarEventDescription}<textarea bind:value={description} maxlength="16000" rows="3"></textarea></label>
      <label class="field">{words.calendarEventLocation}<input bind:value={location} maxlength="1024" /></label>
      {#if action === 'copy' && meeting?.meeting_url}
        <label class="check"><input type="checkbox" bind:checked={includeLink} />{words.calendarIncludeCallLink}</label>
      {/if}
    {/if}
    {#if issue}<p role="alert">{issue}</p>{/if}
    <div class="modal-footer">
      <Button disabled={busy} onclick={close}>{words.cancel}</Button>
      {#if noTarget}
        {#if openSettings}<Button tone="primary" onclick={openSettings}>{words.calendarOpenSettings}</Button>{/if}
      {:else}
        <Button type="submit" tone={action === 'delete' ? 'record' : 'primary'}
          disabled={busy || (action === 'link' ? !link : !selected)}>
          {action === 'delete' ? words.deleteItem : words.save}
        </Button>
      {/if}
    </div>
  </form>
</Modal>
