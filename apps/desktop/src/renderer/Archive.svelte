<script lang="ts">
  import { onMount, type Snippet, untrack } from 'svelte'
  import { ArrowLeft, Captions, Check, FileAudio, FileText, Inbox, RefreshCw, Search, Trash2 } from '@lucide/svelte'
  import type { Locale, Meeting, Theme } from '../shared/contracts'
  import type { Words } from '../shared/i18n'
  import { dayKey, zoneOption } from './shared/dates'
  import { clockText } from './shared/duration'
  import { applyTheme } from './shared/theme'
  import CalendarGrid from './entities/calendar/CalendarGrid.svelte'
  import TagChip from './entities/recording/TagChip.svelte'
  import TagPicker from './entities/recording/TagPicker.svelte'
  import { distinctTags, tagKey } from './entities/recording/tagSelection'
  import Button from './shared/ui/Button.svelte'
  import Modal from './shared/ui/Modal.svelte'
  import CalendarEventDialog from './features/calendar/CalendarEventDialog.svelte'
  import PeopleView from './features/library/PeopleView.svelte'
  import PromptWorkspace from './features/prompts/PromptWorkspace.svelte'
  import { failure, installed, preferences, workspaceApi,
    type Document, type Listing, type Request, type Row, type Preferences } from './features/archive/client'
  import ArchiveDocument from './ArchiveDocument.svelte'
  import Workspace from './Workspace.svelte'

  type Section = 'calendar' | 'inbox' | 'library' | 'archive' | 'people' | 'models' | 'prompts' | 'aiAgents' | 'settings'
  let { request, words, locale, web = false, leave, actions, panel, settings, start, exit, locked = false, prefs = $bindable(preferences()) }: {
    prefs?: Preferences; request: Request; words: Words; locale: Locale; web?: boolean; leave?: () => void
    actions?: Snippet; panel?: Snippet<[Listing | undefined, Meeting[]]>; settings?: Snippet; exit?: Snippet
    start?: (meeting: Meeting, record: boolean) => void; locked?: boolean
  } = $props()
  const themes = ['system','light','dark'] as const
  const small = matchMedia('(max-width: 760px)')
  let sidebarClosed = $state(small.matches || localStorage.getItem('studio.server.sidebar') === 'closed')
  let section = $state<Section>(untrack(() => web ? 'calendar' : 'library'))
  let view = $state(localStorage.getItem('studio.server.view') || (small.matches ? 'listWeek' : 'timeGridWeek'))
  let zone = $state(localStorage.getItem('studio.server.zone') || 'local')
  let theme = $state<Theme>((localStorage.getItem('studio.server.theme') as Theme) || 'system')
  let date = $state(new Date())
  let pageTitle = $state('')
  let selectedEvent = $state<Meeting>()
  let eventAction = $state<'create' | 'update' | 'copy' | 'delete'>()
  let list = $state<Listing>()
  let current = $state<Document>()
  let query = $state('')
  let from = $state('')
  let to = $state('')
  let filter = $state('')
  let selectedTags = $state<string[]>([])
  let queueId = $state('')
  let trash = $state(false)
  let remoteEvents = $state<Meeting[]>([])
  let showMeetings = $state(true)
  let showRecordings = $state(true)
  let showGoogle = $state(true)
  let lastRange = ''
  let range = $state<{ start: string; end: string }>()
  let error = $state('')
  let eventError = $state('')
  let busy = $state(false)
  let editing = $state(false)
  let sequence = 0
  const api = $derived(workspaceApi(request, words))
  const active = $derived(list?.meetings.filter(row => !['ready', 'trash'].includes(row.state)).length ?? 0)
  const recordings = $derived(list?.meetings.filter(row => row.state !== 'trash') ?? [])
  const events = $derived([...(list?.events ?? []), ...remoteEvents])
  const tags = $derived(distinctTags(recordings.flatMap(row => row.tags ?? [])))
  const calendar = { id: 'studio', account: 'studio', name: 'Studio Meeting', color: '#295fba', writable: true, primary: true }
  const schedule = $derived<Meeting[]>([
    ...(showMeetings ? list?.events ?? [] : []), ...(showGoogle ? remoteEvents : []),
    ...(showRecordings ? recordings.filter(row => !row.event || !events.some(e => e.id === row.event)).map(row => ({
      id: 'archive-' + row.id, local_job_id: row.id, title: row.title, start: row.started,
      end: new Date(Date.parse(row.started) + Math.max(60, row.duration || 0) * 1000).toISOString(),
      account: 'studio', calendar: 'archive', calendar_name: words.archive, color: '#227451',
      description: '', attendees: [], all_day: false, start_date: null, end_date: null, url: '', meeting_url: '',
    })) : []),
  ])
  const initialScroll = $derived.by(() => {
    const monday = new Date(date)
    monday.setDate(date.getDate() - (date.getDay() + 6) % 7)
    const sunday = new Date(monday)
    sunday.setDate(monday.getDate() + 6)
    const hours = schedule.flatMap(item => {
      const start = new Date(item.start)
      const key = dayKey(start, zone)
      if (item.all_day || (view === 'timeGridDay' ? key !== dayKey(date)
        : key < dayKey(monday) || key > dayKey(sunday))) return []
      return [Number(new Intl.DateTimeFormat('en', { hour: '2-digit', hourCycle: 'h23',
        timeZone: zoneOption(zone) }).format(start))]
    })
    return String(hours.length ? Math.max(0, Math.min(...hours) - 1) : 9).padStart(2, '0') + ':00:00'
  })
  const rows = $derived(list?.meetings.filter(row => {
    if (section === 'inbox' ? ['ready', 'trash'].includes(row.state) : row.state !== (trash ? 'trash' : 'ready')) return false
    const key = dayKey(new Date(row.started), zone)
    if (section === 'library' && ((from && key < from) || (to && key > to)
        || (filter && filter !== (events.find(e => e.id === row.event)?.account ?? 'archive'))
        || !selectedTags.every(tag => row.tags?.some(t => tagKey(t) === tagKey(tag))))) return false
    return row.title.toLocaleLowerCase(locale).includes(query.trim().toLocaleLowerCase(locale))
  }) ?? [])
  const queued = $derived(rows.find(row => row.id === queueId))
  const models = $derived(installed(list))
  const editLocked = $derived(editing || busy || locked)
  $effect(() => { localStorage.setItem('studio.server.view', view); localStorage.setItem('studio.server.zone', zone) })
  $effect(() => { if (web) { localStorage.setItem('studio.server.theme', theme); applyTheme(theme) } })
  $effect(() => { localStorage.setItem('studio.server.preferences', JSON.stringify(prefs)) })
  $effect(() => {
    if (range && list?.services?.calendar) void loadGoogle(range.start, range.end)
  })
  function toggle() {
    sidebarClosed = !sidebarClosed
    if (!small.matches) localStorage.setItem('studio.server.sidebar', sidebarClosed ? 'closed' : 'open')
  }
  function go(next: Section) {
    if (section !== next) query = ''
    if (small.matches) sidebarClosed = true
    section = next
    current = undefined
    selectedEvent = undefined
    queueId = ''
    trash = false
    error = ''
  }
  function goDate(value: Date) { date = value; if (small.matches) sidebarClosed = true }
  function changed(title: string, _day: Date, start: string, end: string) {
    pageTitle = view === 'dayGridMonth' ? title : new Intl.DateTimeFormat(locale, {
      day: 'numeric', month: 'long', year: 'numeric', timeZone: zoneOption(zone),
    }).formatRange(new Date(start), new Date(Date.parse(end) - 1))
    range = { start, end }
  }
  async function loadGoogle(start: string, end: string) {
    const key = start + '/' + end
    if (lastRange === key) return
    lastRange = key
    try {
      const reply = await request<{ events: Meeting[] }>('events', { start, end })
      if (lastRange === key) { remoteEvents = reply.events; eventError = '' }
    } catch { eventError = words.calendarSyncError }
  }
  export async function refresh(manual = false) {
    const serial = ++sequence
    try {
      const data = await request<Listing>('list', {})
      if (serial !== sequence) return
      list = data
      if (manual) {
        error = ''
        if (range && data.services?.calendar) { lastRange = ''; await loadGoogle(range.start, range.end) }
      }
      if (section === 'inbox' && queueId && data.meetings.some(r => r.id === queueId && r.state === 'ready')) {
        await open(queueId)
      }
    } catch (reason) { if (serial === sequence) error = failure(reason, words) }
  }
  export async function uploaded() {
    go('inbox')
    query = ''
    await refresh()
  }
  onMount(() => {
    void refresh()
    const resize = () => { sidebarClosed = small.matches || localStorage.getItem('studio.server.sidebar') === 'closed' }
    small.addEventListener('change', resize)
    const poll = setInterval(() => { if (!document.hidden && !busy) void refresh() }, 5000)
    return () => { clearInterval(poll); small.removeEventListener('change', resize) }
  })
  async function open(id: string) {
    const row = recordings.find(r => r.id === id)
    if (!row || editing || busy) return
    if (row.state !== 'ready') { go('inbox'); queueId = row.id; return }
    busy = true
    error = ''
    try {
      const doc = await request<Document>('get', { id })
      if (section !== 'library') go('library')
      current = doc
    } catch (reason) { error = failure(reason, words) }
    finally { busy = false }
  }
  async function action(row: Row, name: 'restore' | 'trash' | 'retry' | 'cancel') {
    busy = true
    error = ''
    try {
      await request(name, { id: row.id, revision: row.revision })
      if (name === 'trash') queueId = ''
      await refresh()
    } catch (reason) { error = failure(reason, words) }
    finally { busy = false }
  }
</script>

<Workspace {words} {locale} {date} {goDate} {go} {active} {toggle} {sidebarClosed} {section} {pageTitle}
  bind:view server locked={editLocked} createEvent={() => { selectedEvent = undefined; eventAction = 'create' }}>
  {#snippet calendars()}
    <h3>{words.calendars}</h3>
    <label class="check"><input type="checkbox" bind:checked={showMeetings} />Studio Meeting</label>
    <label class="check"><input type="checkbox" bind:checked={showRecordings} />{words.archive} · {recordings.length}</label>
    {#if list?.services?.calendar}<label class="check"><input type="checkbox" bind:checked={showGoogle} />Google Calendar</label>{/if}
  {/snippet}
  {#snippet footer()}
    <div class="footer stack">
      {#if leave}<Button disabled={editLocked} onclick={leave}><ArrowLeft />{words.archiveBackLocal}</Button>{/if}
      {#if list}<span class="small muted">{(list.free / 1024 ** 3).toFixed(1)} {words.archiveFree}</span>{/if}
    </div>
  {/snippet}
  {#snippet tools()}
    {@render actions?.()}
    <Button tone="icon" label={words.archiveRefresh} onclick={() => refresh(true)}><RefreshCw /></Button>
    {#if !editing}{@render exit?.()}{/if}
  {/snippet}
  {@render panel?.(list, events)}
  {#if error || eventError}<p class="status" role="alert">{error || eventError}</p>{/if}
  {#if Object.values(list?.issues ?? {}).includes('pending')}<p class="status" role="status">{words.archivePending}</p>{/if}
  {#if section === 'calendar'}
    <div class="surface grid">
      {#if list}
      <CalendarGrid {initialScroll} {locale} {words} {view} {date} timeZone={zone} events={schedule} jobs={[]}
        {changed} select={event => { if (event.local_job_id) void open(event.local_job_id); else selectedEvent = event }} />
      {/if}
      {#if list && !schedule.length}<span class="empty-calendar">{words.archiveEmpty}</span>{/if}
    </div>
  {:else if section === 'library' || section === 'inbox'}
    <div class="surface split" class:detail={!!current || !!queued}>
      <div class="items">
        <div class="filters form">
          <label class="field search"><Search /><input type="search" aria-label={words.searchTitle} placeholder={words.searchTitle} bind:value={query} /></label>
          {#if section === 'library'}
            <TagPicker options={tags} value={selectedTags} {words} label={words.filterByTags} change={value => { selectedTags = value }} />
            <label class="field">{words.calendar}
              <select bind:value={filter}>
                <option value="">{words.allCalendars}</option><option value="archive">{words.archive}</option>
                <option value="studio">Studio Meeting</option>
                {#if list?.services?.calendar}<option value="web">Google Calendar</option>{/if}
              </select>
            </label>
            <div class="form-grid">
              <label class="field">{words.dateFrom}<input type="date" bind:value={from} /></label>
              <label class="field">{words.dateTo}<input type="date" bind:value={to} /></label>
            </div>
            <button class="text-link row" disabled={editLocked} onclick={() => { current = undefined; trash = !trash }}>
              {#if trash}<ArrowLeft />{words.archiveAll}{:else}<Trash2 />{words.archiveTrash}{/if}
            </button>
          {/if}
        </div>
        {#each rows as row (row.id)}
          {#if trash}
            <div class="stack restore"><strong>{row.title}</strong>
              <Button disabled={busy} onclick={() => action(row, 'restore')}>{words.archiveRestore}</Button>
            </div>
          {:else}
            <button class="record" class:chosen={row.id === (current?.id ?? queueId)} disabled={editLocked} onclick={() => open(row.id)}>
              {#if section === 'library'}<FileText />{:else}<FileAudio />{/if}
              <span>
                <strong>{row.title}</strong>
                <small class="muted">{new Date(row.started).toLocaleString(locale, { dateStyle: 'medium', timeStyle: 'short' })} ·
                  {row.state === 'ready' ? clockText(row.duration) : words[row.state === 'trash' ? 'archiveTrash' : row.state]}</small>
                {#if row.tags?.length}<span class="row wrap">{#each row.tags as tag}<TagChip {tag} />{/each}</span>{/if}
                {#if list?.issues?.[row.id] === 'conflict'}<small>{words.archiveNamed}</small>{/if}
                {#if row.state === 'running'}<progress value={row.progress} max="1"></progress>{/if}
              </span>
            </button>
          {/if}
        {:else}
          <div class="empty">{#if section === 'inbox'}<Inbox />{words.noInbox}{:else}<Captions />{words.archiveEmpty}{/if}</div>
        {/each}
      </div>
      <div class="item-detail">
        {#if list && current}
          {#key current.id}
            <ArchiveDocument initial={current} {tags} {request} {list} {locale} {words} {web} {events}
              lock={value => { editing = value }} {refresh} back={() => { current = undefined }} queued={() => go('inbox')} />
          {/key}
        {:else if queued}
          {@const job = queued}
          <div class="page stack">
            <div><Button onclick={() => { queueId = '' }}><ArrowLeft />{words.archiveBack}</Button></div>
            <h2>{job.title}</h2>
            <p>{words[job.state === 'trash' ? 'archiveTrash' : job.state]} · {job.model}</p>
            {#if job.state === 'running' || job.state === 'queued'}
              <progress value={job.progress} max="1"></progress>
              <span>{Math.floor((job.progress || 0) * 100)}%</span>
              <Button disabled={busy} onclick={() => action(job, 'cancel')}>{words.cancelTask}</Button>
            {:else}
              {#if job.state === 'failed'}<p>{words.archiveNoSpeech}</p>{/if}
              <Button disabled={busy} onclick={() => action(job, 'retry')}>{words.retry}</Button>
              <Button disabled={busy} onclick={() => action(job, 'trash')}>{words.archiveTrash}</Button>
            {/if}
          </div>
        {:else}
          <div class="empty center"><Captions /><h2>{trash ? words.archiveTrash : words.chooseRecording}</h2>
            <p>{trash ? words.archiveTrashHint : words.chooseRecordingDetail}</p>
            {#if web && !recordings.length}<p>{words.archiveSyncGuide}</p>{/if}
          </div>
        {/if}
      </div>
    </div>
  {:else}
    <div class="surface">
      {#if section === 'people'}
        <PeopleView {api} {words} {locale} openRecording={open} />
      {:else if section === 'prompts'}
        <PromptWorkspace {api} {words} server />
      {:else if section === 'models'}
        <div class="page stack">
          <h2>{words.archiveInstalled}</h2>
          <label class="field">{words.chooseModel}
            <select value={prefs.model || list?.defaultModel} onchange={e => { prefs.model = e.currentTarget.value }}>
              {#each models as model}<option>{model}</option>{/each}
            </select>
          </label>
          {#each list?.models?.filter(item => item.ready) ?? [] as item}
            <div class="model row spread wrap"><strong>{item.id}</strong>
              <span class="muted">{(item.bytes / 1024 ** 2).toFixed(1)} MB · CPU</span>
              <span class="pill ok"><Check />{words.installed}</span>
            </div>
          {/each}
        </div>
      {:else if section === 'aiAgents'}
        <div class="page stack">
          <h2>{words.aiAgents}</h2>
          <p>{list?.services?.provider ?? words.archiveOffline}</p>
          {#if !list?.services?.provider}<p class="muted">{words.archiveAiHint}</p>{/if}
          <Button onclick={() => go('prompts')}>{words.prompts}</Button>
        </div>
      {:else}
        <div class="page stack">
          {@render settings?.()}
          {#if web}
            <label class="field">{words.theme}<select bind:value={theme}>
              {#each themes as item}<option value={item}>{words[item]}</option>{/each}
            </select></label>
          {/if}
          <label class="field">{words.calendarZone}<select bind:value={zone}>
            <option value="local">{words.systemZone}</option>
            {#each Intl.supportedValuesOf('timeZone') as item}<option>{item}</option>{/each}
          </select></label>
          <h2>{words.archiveServices}</h2>
          <p>Google Calendar · {list?.services?.calendar ? words.calendarSyncActive : words.archiveOffline}</p>
          <p>Google Drive · {list?.services?.folder || words.archiveOffline}</p>
          <p>{words.aiAgents} · {list?.services?.provider || words.archiveOffline}</p>
          <p class="muted">{words.archiveSyncGuide}</p>
          <p>{words.archive} · {recordings.length} · {((list?.free ?? 0) / 1024 ** 3).toFixed(1)} {words.archiveFree}</p>
        </div>
      {/if}
    </div>
  {/if}
</Workspace>

{#if eventAction}
  <CalendarEventDialog action={eventAction} meeting={selectedEvent} calendars={[calendar]} accounts={[]} {events} {words} {api} {locale}
    close={() => { eventAction = undefined }} saved={async event => {
      eventAction = undefined
      selectedEvent = event
      await refresh()
    }} />
{:else if selectedEvent}
  {@const event = selectedEvent}
  <Modal title={event.title} label={words.close} close={() => { selectedEvent = undefined }}>
    <div class="stack overflow">
      <p>{new Date(event.start).toLocaleString(locale)} – {new Date(event.end).toLocaleString(locale)}</p>
      {#if event.description}<p>{event.description}</p>{/if}
      {#if event.event_location}<p>{event.event_location}</p>{/if}
      {#if event.attendees.length}<p>{event.attendees.join(', ')}</p>{/if}
      {#if event.meeting_url}<button class="text-link" onclick={() => api.openLink(event.meeting_url)}>{words.callLink}</button>{/if}
      {#each recordings.filter(row => row.event === event.id) as row}
        <Button onclick={() => open(row.id)}><FileAudio />{row.title}</Button>
      {/each}
      <div class="row wrap">
        {#if start}
          <Button tone="primary" onclick={() => { start?.(event, true); selectedEvent = undefined }}>{words.archiveNew}</Button>
          <Button onclick={() => { start?.(event, false); selectedEvent = undefined }}>{words.archiveLoad}</Button>
        {/if}
        {#if event.account === 'studio'}
          <Button onclick={() => { eventAction = 'update' }}>{words.editCalendarEvent}</Button>
          <Button onclick={() => { eventAction = 'delete' }}>{words.deleteCalendarEvent}</Button>
        {:else}
          <Button onclick={() => { eventAction = 'copy' }}>{words.copyCalendarEvent}</Button>
        {/if}
      </div>
    </div>
  </Modal>
{/if}

<style>
  .footer { margin-top: auto; }
  .surface { flex: 1; min-height: 0; margin: 0 17px 15px; overflow: auto; border-radius: 10px; border: 1px solid var(--line); background: var(--surface); }
  .grid { position: relative; overflow: hidden; }
  .empty-calendar { position: absolute; top: 90px; left: 50%; transform: translateX(-50%); padding: 8px; background: var(--surface); border: 1px solid var(--line); border-radius: 8px; color: var(--muted); }
  .split { display: grid; grid-template-columns: minmax(235px,300px) minmax(0,1fr); overflow: hidden; }
  .items { border-right: 1px solid var(--line); overflow: auto; padding: 8px 0; }
  .filters { padding: 7px 11px 13px; border-bottom: 1px solid var(--line); }
  .form-grid { grid-template-columns: repeat(2,minmax(0,1fr)); }
  .search { position: relative; }
  .search :global(svg) { position: absolute; left: 8px; top: 8px; }
  .search input { padding-left: 29px; }
  .record { width: 100%; padding: 11px 12px; border: 0; background: transparent; text-align: left; display: flex; gap: 9px; align-items: flex-start; }
  .record.chosen { background: var(--accent-soft); }
  .record:hover { background: var(--soft); }
  .record > span { display: grid; gap: 4px; min-width: 0; }
  .record strong { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .record :global(svg) { margin-top: 2px; color: var(--accent); }
  .item-detail { overflow: auto; }
  .center { height: 100%; align-content: center; }
  .status { padding: 4px 17px 12px; }
  .page { padding: clamp(14px,3vw,32px); max-width: 840px; gap: 18px; overflow-wrap: anywhere; }
  .model { padding: 16px 0; border-top: 1px solid var(--line); }
  .restore { padding: 10px; }
  [role=alert] { color: var(--danger); }
  @media(max-width: 935px) {
    .split { grid-template-columns: minmax(0,1fr); }
    .split.detail .items, .split:not(.detail) .item-detail { display: none; }
    .surface { margin: 0 9px 10px; }
  }
</style>
