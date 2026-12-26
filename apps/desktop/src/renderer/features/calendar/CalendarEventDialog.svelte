<script lang="ts">
  import { onMount, untrack } from 'svelte'
  import type { Account, CalendarConnector, Desktop, Locale, Meeting, WorkCalendar } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import { calendarSource, calendarSourceLabel } from '../../entities/meeting/calendarSource'
  import MeetingSource from '../../entities/meeting/MeetingSource.svelte'
  import { meetingSchedule } from '../../entities/meeting/meetingSchedule'
  import Button from '../../shared/ui/Button.svelte'
  import Modal from '../../shared/ui/Modal.svelte'

  let { action, meeting, calendars, accounts, events, plugins = [], copies = [], authorizing, syncing,
    calendarLabels = {}, accountLabels = {}, locale = 'en', zone = 'local', api, words, close, openSettings, saved }: {
    action: 'create' | 'copy' | 'update' | 'delete' | 'link'; meeting?: Meeting
    calendars: WorkCalendar[]; accounts: Account[]; events: Meeting[]
    plugins?: CalendarConnector[]; copies?: Meeting[]; authorizing?: boolean; syncing?: boolean
    calendarLabels?: Record<string, string>; accountLabels?: Record<string, string>
    locale?: Locale; zone?: string
    api: Pick<Desktop, 'call' | 'onEvent' | 'openLink'>; words: Words; close: () => void; saved: (event?: Meeting) => Promise<void>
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
  const fixedTarget = $derived(action === 'update' || action === 'delete')
  const source = $derived(calendars.find((item) => item.account === meeting?.account && item.id === meeting.calendar))
  const otherCalendars = $derived(calendars.filter((item) => item.connected !== false
    && (action !== 'copy' || item.account !== meeting?.account || item.id !== meeting.calendar)))
  const destinations = $derived(action !== 'copy' ? otherCalendars : otherCalendars.filter((item) => !copies.some(
    (copy) => copy.account === item.account && copy.calendar === item.id)))
  const options = $derived(destinations.filter((item) => item.writable))
  const eligible = $derived((fixedTarget ? [source] : destinations).filter((item): item is WorkCalendar =>
    !!item?.can_authorize_write && item.connected !== false))
  const permissionAccounts = $derived(accounts.flatMap((account) => {
    if (account.calendar_connected === false || account.calendar_write || !eligible.some((row) => row.account === account.id)) return []
    const plugin = plugins.find((item) => item.id === account.calendar_plugin && item.auth === 'google' && item.write)
    return plugin ? [{ account, plugin }] : []
  }))
  const noTarget = $derived(action !== 'link'
    && (fixedTarget ? !source?.writable || source.connected === false : !options.length))
  const allCopied = $derived(action === 'copy' && otherCalendars.some((item) => item.writable) && !options.length)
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
  let chosenAccount = $state('')
  let requestAccount = $state('')
  const permission = $derived(permissionAccounts.find(({ account }) => account.id === chosenAccount) ?? permissionAccounts[0])
  const granted = $derived(!!requestAccount && accounts.some((account) => account.id === requestAccount && account.calendar_write))
  const waiting = $derived(!!requestAccount && (!granted || syncing))
  const selected = $derived(fixedTarget ? (noTarget ? undefined : source) : options.find((item) => key(item) === target))

  onMount(() => api.onEvent(({ event, data }) => {
    if (event === 'googleAuthFailed' && requestAccount) {
      issue = data.message ?? words.failed
      requestAccount = ''
    }
  }))

  function identity(calendar?: WorkCalendar, event?: Meeting) {
    const account = calendar?.account ?? event?.account ?? ''
    const id = calendar?.id ?? event?.calendar ?? ''
    return calendarSource(calendar, accounts.find((row) => row.id === account), plugins,
      event, calendarLabels[account + '/' + id], accountLabels[account])
  }

  function label(calendar?: WorkCalendar, event?: Meeting) {
    return calendarSourceLabel(identity(calendar, event))
  }

  async function allowEditing() {
    if (!permission || authorizing || waiting || busy) return
    busy = true
    issue = ''
    try {
      const { account, plugin } = permission
      const url = await api.call<string>('authorize', { account: account.id, calendar_plugin: plugin.id, calendar_write: true })
      requestAccount = account.id
      try { await api.openLink(url) }
      catch (error) { await api.call('cancelAuthorize'); throw error }
    } catch (error) {
      requestAccount = ''
      issue = error instanceof Error ? error.message : String(error)
    } finally { busy = false }
  }

  async function cancel() {
    if (busy) return
    if (requestAccount && !granted) {
      busy = true
      try { await api.call('cancelAuthorize') }
      catch (error) { issue = error instanceof Error ? error.message : String(error); return }
      finally { busy = false }
    }
    close()
  }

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
          ...(fixedTarget && meeting?.version ? { version: meeting.version } : {}),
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

<Modal title={words[titles[action]]} label={words.close} close={() => void cancel()}>
  <form class="stack" onsubmit={(event) => { event.preventDefault(); void submit() }}>
    {#if fixedTarget}
      <MeetingSource source={identity(source, meeting)} color={source?.color ?? meeting?.color} showAccount {words} />
    {/if}
    {#if noTarget}
      {#if waiting}
        <p role="status">{granted ? words.syncing : words.googleWaiting}</p>
      {:else if permission}
        <p>{words.calendarWritePermission}</p>
        {#if permissionAccounts.length > 1}
          <label class="field">{words.calendarConnections}
            <select value={permission.account.id} onchange={(event) => { chosenAccount = event.currentTarget.value }}>
              {#each permissionAccounts as { account, plugin } (account.id)}
                <option value={account.id}>{plugin.name} · {account.email}</option>
              {/each}
            </select>
          </label>
        {:else}
          <p class="small muted">{permission.plugin.name} · {permission.account.email}</p>
        {/if}
      {:else}
        <p>{fixedTarget ? words.calendarWriteUnavailable : action === 'create' ? words.calendarNoWritableCreate
          : allCopied ? words.calendarCopyExists : words.calendarNoWritableTarget}</p>
      {/if}
    {:else if action === 'link'}
      <label class="field">{words.chooseCalendarEvent}
        <select bind:value={link} required>
          <option value="">{words.chooseCalendarEvent}</option>
          {#each related as item (item.id)}
            <option value={item.id}>{item.title} · {label(calendars.find((row) => row.account === item.account && row.id === item.calendar), item)} · {dateValue(item.start).replace('T', ' ')}</option>
          {/each}
        </select>
      </label>
    {:else if action === 'delete'}
      {#if meeting}
        <div>
          <p><strong>{meeting.title || words.noMeeting}</strong></p>
          <p class="small muted">{meetingSchedule(meeting, locale, zone, words.allDay)}</p>
        </div>
      {/if}
      <p>{words.deleteCalendarEventDetail}</p>
    {:else}
      {#if action !== 'update'}
        <label class="field">{words.calendars}
          <select bind:value={target} required>
            <option value="">{words.chooseCalendarTarget}</option>
            {#each options as item (key(item))}
              <option value={key(item)}>{label(item)}</option>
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
      <Button disabled={busy} onclick={() => void cancel()}>{noTarget && waiting && !granted ? words.googleCancelSignIn : words.cancel}</Button>
      {#if noTarget}
        {#if !waiting && permission}
          <Button tone="primary" disabled={busy || authorizing} onclick={() => void allowEditing()}>{words.enableCalendarEditing}</Button>
        {:else if !waiting && !allCopied && openSettings}
          <Button tone="primary" onclick={openSettings}>{words.calendarOpenSettings}</Button>
        {/if}
      {:else}
        <Button type="submit" tone={action === 'delete' ? 'record' : 'primary'}
          disabled={busy || (action === 'link' ? !link : !selected)}>
          {action === 'delete' ? words.deleteCalendarEvent : words.save}
        </Button>
      {/if}
    </div>
  </form>
</Modal>
