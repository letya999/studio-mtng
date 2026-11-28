<script lang="ts">
  import { onMount } from 'svelte'
  import {
    ArrowUpRight, CalendarDays, Captions, ChevronLeft, ChevronRight, Circle, CircleCheck,
    Ellipsis, FileAudio, FileText, FolderOpen, HardDrive, Inbox, PanelLeftClose, PanelLeftOpen, Plus, RefreshCw, Search, Settings2,
    Square, Trash2, X,
  } from '@lucide/svelte'
  import type { Job, Locale, Meeting, Snapshot, StudioEvent, Transcript, WorkCalendar } from '../shared/contracts'
  import type { Message } from '../shared/i18n'
  import { wordsFor } from '../shared/i18n'
  import Button from './shared/ui/Button.svelte'
  import Modal from './shared/ui/Modal.svelte'
  import { dateLabel, dayKey, shortDate, time, zoneOption } from './shared/dates'
  import CalendarGrid from './features/calendar/CalendarGrid.svelte'
  import MiniCalendar from './features/calendar/MiniCalendar.svelte'
  import MeetingDetails from './features/calendar/MeetingDetails.svelte'
  import { localMeetings, localCalendarColor, localCalendarKey } from './features/calendar/localMeetings'
  import { clockText } from './shared/duration'
  import RecordingCard from './features/recording/RecordingCard.svelte'
  import AudioPreview from './features/recording/AudioPreview.svelte'
  import Settings from './features/settings/Settings.svelte'
  import { settingsSections, type SettingsSection } from './features/settings/sections'
  import TranscriptView from './features/library/TranscriptView.svelte'

  const params = new URLSearchParams(location.search)
  const tray = params.get('view') === 'tray'
  const api = window.studio
  let connectivity = $state('')
  let snapshot = $state<Snapshot>({
    version: 0, default_model: 'gigaam-v3-e2e-rnnt', jobs: [], events: [], calendars: [],
    accounts: [], destinations: [], models: [],
    obs: { connected: false, recording: false, started: '', origin: 'obs', problem: '', binary: '' },
    settings: {}, syncing: false, paths: { recordings: '', outputs: '', models: '' }, export_progress: {},
  })
  const locale: Locale = $derived(snapshot.settings.locale ?? 'en')
  const words = $derived(wordsFor(locale))
  const timeZone = $derived(snapshot.settings.calendar_zone ?? 'local')
  const recording = $derived(snapshot.recording?.active ?? snapshot.obs.recording)
  const native = $derived(snapshot.recording?.backend === 'native' || (
    !snapshot.recording && snapshot.settings.capture_backend !== 'obs'
  ))
  let section = $state<'calendar' | 'inbox' | 'library' | 'models' | 'settings'>('calendar')
  let settingsSection = $state<SettingsSection>('calendars')
  let settingsReturn: Exclude<typeof section, 'settings'> = 'calendar'
  const calendarUIKey = 'studio.calendar-layout'
  type CalendarLayout = {
    sidebarClosed?: boolean; detailMode?: 'dialog' | 'side'
    hiddenAccounts?: Record<string, boolean>; closedAccounts?: Record<string, boolean>
    visibleCalendars?: Record<string, boolean>
  }
  function loadCalendarLayout(): CalendarLayout {
    try { return JSON.parse(localStorage.getItem(calendarUIKey) ?? '{}') ?? {} }
    catch { return {} }
  }
  let layout = $state<CalendarLayout>(loadCalendarLayout())
  let sidebarClosed = $derived(Boolean(layout.sidebarClosed))
  let detailMode = $derived(layout.detailMode ?? 'side')
  let view = $state('timeGridWeek')
  let date = $state(new Date())
  let pageTitle = $state('')
  let lastSync = ''
  let activeMeeting = $state<Meeting>()
  const calendarZones = $derived(Object.fromEntries(snapshot.calendars.map((item) => {
    const key = item.account + '/' + item.id
    return [key, snapshot.settings.calendar_zones?.[key] ?? item.timeZone ?? timeZone]
  })))
  const eventZone = $derived(activeMeeting
    ? calendarZones[activeMeeting.account + '/' + activeMeeting.calendar] ?? timeZone : timeZone)
  let draft = $state<Job>()
  let matching = $state<Meeting[]>([])
  let content = $state<Transcript>()
  let review = $state(false)
  let query = $state('')
  let tagQuery = $state('')
  let deleteTarget = $state<Job>()
  let deleting = $state(false)
  let deleteProblem = $state('')
  let from = $state('')
  let to = $state('')
  let filterCalendar = $state('')
  let selectedJob = $state('')
  let noticeText = $state('')
  let problem = $state(false)
  let timeout: ReturnType<typeof setTimeout>
  let busy = $state(false)
  let clock = $state(Date.now())
  const signInRequired = $derived(snapshot.accounts.filter((account) => account.needs_sign_in))
  const staleCalendars = $derived(snapshot.calendars.flatMap((calendar) => {
    const updated = calendar.last_synced_at && new Date(calendar.last_synced_at)
    const minutes = updated ? Math.floor((clock - updated.getTime()) / 60_000) : 0
    const account = snapshot.accounts.find((item) => item.id === calendar.account)
    if (!(minutes >= 60 || !updated && calendar.sync_error)) return []
    return [{ calendar, updated, minutes, account }]
  }))
  let inFlight = false
  const sidebar = [
    { id: 'calendar', icon: CalendarDays }, { id: 'inbox', icon: Inbox },
    { id: 'library', icon: Captions }, { id: 'models', icon: HardDrive },
    { id: 'settings', icon: Settings2 },
  ] as const
  const views = [
    { id: 'timeGridDay', label: 'day' }, { id: 'timeGridWeek', label: 'week' },
    { id: 'dayGridMonth', label: 'month' }, { id: 'listWeek', label: 'agenda' },
  ] as const
  const states: Record<Job['state'], Message> = {
    inbox: 'pending', queued: 'queued', running: 'running', cancelled: 'cancelled',
    failed: 'failed', review: 'review', ready: 'ready',
  }
  const stages: Record<string, Message> = {
    extract: 'extract', transcribe: 'transcription', diarize: 'diarization', export: 'exporting',
  }
  const localEvents = $derived(localMeetings(snapshot.jobs, words.localRecordings))
  const availableCalendars = $derived(new Map(snapshot.calendars.map((item) => [item.account + '/' + item.id, item])))
  const calendarEvents = $derived([...snapshot.events, ...localEvents].filter((item) => {
    const key = item.account + '/' + item.calendar
    return !layout.hiddenAccounts?.[item.account] && calendarVisible(key, availableCalendars.get(key))
  }).map((item) => ({ ...item, color: snapshot.settings.calendar_colors?.[item.account + '/' + item.calendar] ?? item.color })))
  const tagSearch = $derived(tagQuery.trim().toLocaleLowerCase(locale))
  const visibleEvents = $derived(calendarEvents.filter((item) => !tagSearch ||
    snapshot.event_tags?.[item.id]?.some((tag) => tag.toLocaleLowerCase(locale).includes(tagSearch))))
  const tagResults = $derived(tagSearch
    ? [...visibleEvents].sort((a, b) => Date.parse(b.start) - Date.parse(a.start)).slice(0, 30) : [])
  const inbox = $derived(snapshot.jobs.filter((job) => !['review', 'ready'].includes(job.state)))
  const archive = $derived(snapshot.jobs.filter((job) => {
    if (!job.result || !['ready', 'review'].includes(job.state)) return false
    if (!job.title.toLocaleLowerCase(locale).includes(query.toLocaleLowerCase(locale))) return false
    const key = dayKey(new Date(job.started))
    if (from && key < from || to && key > to) return false
    const event = snapshot.events.find((item) => item.id === job.event_key)
    const calendar = event ? event.account + '/' + event.calendar
      : ['file', 'native'].includes(job.origin) && !job.event_key ? localCalendarKey : ''
    return !filterCalendar || calendar === filterCalendar
  }))
  const selected = $derived(inbox.find((item) => item.id === selectedJob))
  const related = $derived(snapshot.jobs.filter((item) =>
    item.id === activeMeeting?.local_job_id || item.event_key === activeMeeting?.id))
  const uiLabels = $derived(new Map(Object.entries(words).map(([key, value]) => [value, key])))
  const elapsed = $derived.by(() => {
    const started = snapshot.recording?.started ?? snapshot.obs.started
    const since = started ? new Date(started).getTime() : clock
    const seconds = Math.max(0, Math.floor((clock - since) / 1000))
    return [Math.floor(seconds / 60), seconds % 60].map((value) => String(value).padStart(2, '0')).join(':')
  })

  function notice(text: string, error = false) {
    noticeText = text
    problem = error
    clearTimeout(timeout)
    timeout = setTimeout(() => { noticeText = '' }, error ? 10_500 : 4500)
  }

  async function refresh() {
    if (!api || inFlight) return
    inFlight = true
    try {
      snapshot = await api.call<Snapshot>('snapshot')
      connectivity = ''
    } catch (error) {
      connectivity = String((error as Error).message ?? error)
    } finally { inFlight = false }
  }

  function theme() {
    const choice = snapshot.settings.theme ?? 'system'
    document.documentElement.dataset.theme = choice === 'system'
      ? (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light') : choice
  }
  $effect(theme)
  $effect(() => { document.documentElement.lang = locale })
  $effect(() => { localStorage.setItem(calendarUIKey, JSON.stringify(layout)) })

  async function act(fn: () => Promise<unknown>) {
    try { await fn(); await refresh() }
    catch (error) { notice(String((error as Error).message ?? error), true) }
  }

  function signInAgain(account: string) {
    if (api) void act(async () => {
      const url = await api.call<string>('authorize', { account })
      try { await api.openLink(url) }
      catch (error) { await api.call('cancelAuthorize'); throw error }
    })
  }

  function syncAge(minutes: number) {
    const hours = new Intl.NumberFormat(locale, { style: 'unit', unit: 'hour' })
    const mins = new Intl.NumberFormat(locale, { style: 'unit', unit: 'minute' })
    return `${hours.format(Math.floor(minutes / 60))} ${mins.format(minutes % 60)}`
  }

  async function showDraft(id: string, url = '') {
    if (!api) return
    const fresh = await api.call<Snapshot>('snapshot')
    snapshot = fresh
    const job = fresh.jobs.find((item) => item.id === id)
    if (!job) return
    matching = await api.call<Meeting[]>('match', { id, url })
    const linked = fresh.events.find((item) => item.id === job.event_key)
    if (linked && !matching.some((item) => item.id === linked.id)) matching = [linked, ...matching]
    draft = job
  }

  async function showTranscript(id: string, nameVoices = false) {
    if (!api) return
    const result = await api.call<Transcript>('transcript', { id })
    review = nameVoices
    content = result
    section = 'library'
  }

  function receive(event: StudioEvent) {
    switch (event.event) {
      case 'recorded':
        if (!tray && event.data.id) void act(() => showDraft(event.data.id!))
        break
      case 'transcribed':
        if (!tray && event.data.id && !draft) {
          void act(() => showTranscript(event.data.id!, event.data.review))
        }
        break
      case 'jobFailed':
        if (!tray && event.data.id && !draft) {
          go('inbox')
          selectedJob = event.data.id
        }
        notice(event.data.message ?? words.failed, true)
        break
      case 'account':
        notice(words.connectedAccount)
        break
      case 'queuedExternal':
        if (!tray && event.data.id) { go('inbox'); selectedJob = event.data.id }
        notice(words.queuedExternal)
        break
      case 'exported':
        if (content && api && content.job.id === event.data.id) void act(async () => {
          content = await api.call<Transcript>('transcript', { id: event.data.id })
        })
        notice(words.uploadDone)
        break
      case 'failure':
      case 'googleAuthFailed': notice(event.data.message ?? words.failed, true); break
      case 'detected': notice(`${event.data.id ?? words.detector} · ${event.data.review ? words.callStarted : words.callEnded}`); break
    }
    void refresh()
  }

  onMount(() => {
    if (!api && import.meta.env.DEV && params.has('fixture')) {
      void import('./shared/fixture').then(({ demo }) => { snapshot = demo; date = new Date(2026, 10, 25) })
    }
    const remove = api?.onEvent(receive)
    function interaction(event: Event) {
      const target = event.target instanceof Element && event.target.closest(
        'button, a, input, select, textarea, summary, form, dialog, [role="button"], [data-log]',
      )
      if (!target || !api) return
      const label = target.getAttribute('aria-label') ?? target.textContent?.trim() ?? ''
      const group = target.parentElement?.closest('[data-log]')?.getAttribute('data-log')
      const index = Array.from(target.parentElement?.children ?? []).indexOf(target)
      const fallback = [group, target.tagName.toLowerCase(), index].filter((part) => part != null).join('.')
      const key = target.getAttribute('data-log') ?? uiLabels.get(label) ?? fallback
      api.logUi(event.type, (tray ? 'tray' : section) + ':' + key)
    }
    const interactions = ['click', 'change', 'submit', 'cancel']
    for (const event of interactions) document.addEventListener(event, interaction, true)
    const preference = matchMedia('(prefers-color-scheme: dark)')
    preference.addEventListener('change', theme)
    void refresh()
    const interval = setInterval(() => { clock = Date.now(); void refresh() }, 1400)
    return () => {
      remove?.()
      for (const event of interactions) document.removeEventListener(event, interaction, true)
      clearInterval(interval)
      clearTimeout(timeout)
      preference.removeEventListener('change', theme)
    }
  })

  function go(next: typeof section, subsection?: SettingsSection) {
    if (next === 'settings') {
      if (section !== 'settings') settingsReturn = section
      if (subsection) settingsSection = subsection
      layout.sidebarClosed = false
    }
    section = next
    activeMeeting = undefined
    if (next !== 'library') content = undefined
    if (next !== 'inbox') selectedJob = ''
  }
  function toggleRecord() {
    if (!api || busy) return
    busy = true
    void act(() => api.call(recording ? 'recordStop' : 'recordStart'))
      .finally(() => { busy = false })
  }
  function addMedia() {
    if (!api) return
    void act(async () => {
      const media = await api.choose('media')
      if (!media) return
      const job = await api.call<Job>('importMedia', { media })
      go('inbox')
      await showDraft(job.id)
    })
  }
  async function importMeetingRecording(path: string) {
    const meeting = activeMeeting
    if (!api || !meeting || meeting.local_job_id) return
    const job = await api.call<Job>('importMedia', { media: path, event: meeting.id })
    matching = [meeting]
    activeMeeting = undefined
    draft = job
    await refresh()
  }
  function goDate(next: Date) { date = next; section = 'calendar' }
  function move(by: number) {
    if (view === 'dayGridMonth') goDate(new Date(date.getFullYear(), date.getMonth() + by, 1))
    else goDate(new Date(date.getFullYear(), date.getMonth(),
                        date.getDate() + by * (view === 'timeGridDay' ? 1 : 7)))
  }
  function rangeChanged(title: string, _day: Date, start: string, end: string) {
    pageTitle = view === 'dayGridMonth' ? title : new Intl.DateTimeFormat(locale, {
      day: 'numeric', month: 'long', year: 'numeric', timeZone: zoneOption(timeZone),
    }).formatRange(new Date(start), new Date(new Date(end).getTime() - 1))
    const key = start + '/' + end
    if (key !== lastSync && api) {
      lastSync = key
      void act(() => api.call('sync', { start, end }))
    }
  }
  function calendarVisible(key: string, calendar?: WorkCalendar) {
    return layout.visibleCalendars?.[key] ?? calendar?.selected ?? true
  }
  function selectCalendar(key: string, calendar?: WorkCalendar) {
    layout.visibleCalendars = { ...layout.visibleCalendars, [key]: !calendarVisible(key, calendar) }
  }

  function showCalendarEvent(event: Meeting) {
    const day = event.start_date ?? dayKey(new Date(event.start), timeZone)
    go('calendar')
    date = new Date(day + 'T12:00:00')
    activeMeeting = event
  }

  function selectJob(job: Job) {
    if (section === 'inbox') selectedJob = job.id
    else void act(() => showTranscript(job.id))
  }

  function askDelete(job: Job) {
    deleteProblem = ''
    deleteTarget = job
  }

  function activateRecordAction(event: MouseEvent & { currentTarget: HTMLButtonElement }, action: () => void) {
    event.currentTarget.closest<HTMLElement>('[popover]')?.hidePopover()
    action()
  }

  function recordMenuKeys(event: KeyboardEvent & { currentTarget: HTMLDivElement }) {
    if (event.key === 'Tab') { event.currentTarget.hidePopover(); return }
    if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) return
    const items = [...event.currentTarget.querySelectorAll<HTMLButtonElement>('button')]
    const index = items.findIndex((item) => item === document.activeElement)
    const next = event.key === 'Home' ? 0 : event.key === 'End' ? items.length - 1
      : (index + (event.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length
    event.preventDefault()
    items[next]?.focus()
  }

  async function deleteTranscript() {
    if (!api || !deleteTarget || deleting) return
    const id = deleteTarget.id
    deleting = true
    deleteProblem = ''
    try {
      await api.removeTranscript(id)
      if (content?.job.id === id) content = undefined
      deleteTarget = undefined
      await refresh()
      notice(words.transcriptDeleted)
    } catch (error) { deleteProblem = String((error as Error).message ?? error) }
    finally { deleting = false }
  }
</script>

{#snippet recordButton()}
  <Button tone={recording ? 'record' : 'primary'} disabled={!api || busy} onclick={toggleRecord}>
    {#if recording}<Square fill="currentColor" />{words.stopRecording}<span class="mono">{elapsed}</span>
    {:else}<Circle fill="currentColor" />{words.startRecording}{/if}
  </Button>
{/snippet}

{#snippet meetingBody(meeting: Meeting)}
  {@const account = snapshot.accounts.find((item) => item.id === meeting.account)}
  <MeetingDetails {meeting} {locale} {words} {api} zone={eventZone}
    calendar={snapshot.settings.calendar_labels?.[meeting.account + '/' + meeting.calendar] ?? meeting.calendar_name}
    account={account ? snapshot.settings.account_labels?.[account.id] || account.email : undefined}
    folder={snapshot.settings.meeting_files_dir} alternate={detailMode === 'side' ? 'dialog' : 'side'}
    switchView={() => { layout.detailMode = detailMode === 'side' ? 'dialog' : 'side' }}
    importRecording={importMeetingRecording} tags={snapshot.event_tags?.[meeting.id] ?? []}
    searchTag={(tag) => { tagQuery = tag; activeMeeting = undefined }}
    saveTags={async (tags) => {
      if (!api) return
      const saved = await api.call<string[]>('setEventTags', { id: meeting.id, tags })
      snapshot.event_tags = { ...snapshot.event_tags, [meeting.id]: saved }
    }} />
  {#each related as job (job.id)}
    <Button tone="primary" onclick={() => {
      if (job.result && ['review', 'ready'].includes(job.state)) {
        activeMeeting = undefined
        void act(() => showTranscript(job.id))
      } else if (['inbox', 'failed', 'cancelled'].includes(job.state)) {
        activeMeeting = undefined
        void act(() => showDraft(job.id))
      } else { go('inbox'); selectedJob = job.id }
    }}><Captions />{['review', 'ready'].includes(job.state) ? words.transcript
      : ['inbox', 'failed', 'cancelled'].includes(job.state) ? words.transcribe : words[states[job.state]]}</Button>
  {/each}
{/snippet}

{#if tray}
  <div class="tray-panel stack">
    <div class="row spread"><strong>{words.appName}</strong><span class:ok={native || snapshot.obs.connected} class="pill">
      {recording ? words.recording : native ? words.nativeSource : snapshot.obs.connected ? words.obsReady : words.obsWaiting}
    </span></div>
    <p class="muted small">{noticeText || (native ? words.readyForRecording : words.trayHint)}</p>
    {@render recordButton()}
    <Button onclick={() => { void api?.showMain() }}>{words.openStudio}<ArrowUpRight /></Button>
  </div>
{:else}
  <div class="workspace" class:sidebar-closed={sidebarClosed}>
    {#if !sidebarClosed}
    <aside class="sidebar" id="workspace-sidebar">
      {#if section === 'settings'}
        <div class="settings-sidebar-head">
          <Button tone="icon" label={words.backFromSettings} onclick={() => go(settingsReturn)}><ChevronLeft /></Button>
          <strong>{words.settings}</strong>
        </div>
        <nav aria-label={words.settings}>
          {#each settingsSections as item}
            <button type="button" class:chosen={settingsSection === item} aria-current={settingsSection === item ? 'page' : undefined}
              onclick={() => { settingsSection = item }}><span>{words[item]}</span></button>
          {/each}
        </nav>
      {:else}
      <div class="identity">
        <div class="mark"><CalendarDays /></div>
        <div><strong>{words.appName}</strong><div class="small muted">{words.workspace}</div></div>
      </div>
      <nav aria-label={words.workspace}>
        {#each sidebar as item}
          <button type="button" class:chosen={section === item.id} aria-current={section === item.id ? 'page' : undefined}
            data-log={'nav.' + item.id}
            onclick={() => go(item.id)}>
            <item.icon /><span>{words[item.id]}</span>
            {#if item.id === 'inbox' && inbox.length}<small>{inbox.length}</small>{/if}
          </button>
        {/each}
      </nav>
      {#if section === 'calendar'}
      <hr class="separator" />
      <MiniCalendar {date} {locale} {words} select={goDate} />
      <div class="work-calendars">
        <div class="row spread">
          <h3>{words.calendars}</h3>
          <Button tone="icon" label={words.connect} onclick={() => go('settings', 'googleIntegration')}><Plus /></Button>
        </div>
        {#each snapshot.accounts as account (account.id)}
          <div class="account-group">
            <div class="account-switch row">
              <label title={account.email}>
                <input type="checkbox" checked={!layout.hiddenAccounts?.[account.id]}
                  onchange={() => { layout.hiddenAccounts = { ...layout.hiddenAccounts, [account.id]: !layout.hiddenAccounts?.[account.id] } }} />
                <span>{snapshot.settings.account_labels?.[account.id] || account.name}</span>
              </label>
              <button type="button" class="account-expand" aria-expanded={!layout.closedAccounts?.[account.id]}
                aria-label={words.accountCalendars + ' · ' + account.email}
                onclick={() => { layout.closedAccounts = { ...layout.closedAccounts, [account.id]: !layout.closedAccounts?.[account.id] } }}>
                <ChevronRight />
              </button>
            </div>
            {#if !layout.closedAccounts?.[account.id]}
            {#each snapshot.calendars.filter((item) => item.account === account.id) as item (item.id)}
              {@const key = item.account + '/' + item.id}
              <button class="calendar-filter" type="button" aria-pressed={calendarVisible(key, item)} data-log="calendar.filter"
                disabled={layout.hiddenAccounts?.[account.id]} onclick={() => selectCalendar(key, item)}>
                <span class="calendar-dot" style:background={snapshot.settings.calendar_colors?.[key] ?? item.color}></span>
                <span class="calendar-name" title={snapshot.settings.calendar_labels?.[key] || item.name}>
                  {snapshot.settings.calendar_labels?.[key] || item.name}</span>
                {#if calendarVisible(key, item)}<CircleCheck />{/if}
              </button>
            {/each}
            {/if}
          </div>
        {/each}
        {#if localEvents.length}
          <button class="calendar-filter" type="button" aria-pressed={calendarVisible(localCalendarKey)}
            data-log="calendar.filter.local" onclick={() => selectCalendar(localCalendarKey)}>
            <span class="calendar-dot" style:background={localCalendarColor}></span>
            <span class="calendar-name">{words.localRecordings}</span>
            {#if calendarVisible(localCalendarKey)}<CircleCheck />{/if}
          </button>
        {/if}
        {#if !snapshot.accounts.length}
          <button class="text-link" type="button" onclick={() => go('settings', 'googleIntegration')}>{words.connect}<ArrowUpRight /></button>
        {/if}
      </div>
      {/if}
      <button type="button" class="obs-state" onclick={() => go('settings', 'recordingMode')}>
        <span class:linked={native || snapshot.obs.connected} class:live={recording}></span>
        {recording ? words.recording : native ? words.readyNative : snapshot.obs.connected ? words.obsReady : words.obsWaiting}
      </button>
      {/if}
    </aside>
    {/if}

    <div class="work-area">
      <header class="topbar">
        <div class="row wrap">
          <Button tone="icon" label={sidebarClosed ? words.showSidebar : words.hideSidebar}
            onclick={() => { layout.sidebarClosed = !sidebarClosed }}>
            {#if sidebarClosed}<PanelLeftOpen />{:else}<PanelLeftClose />{/if}
          </Button>
          {#if section === 'calendar'}
            <Button onclick={() => goDate(new Date())}>{words.today}</Button>
            <div class="row arrows">
              <Button tone="icon" label={words.previous} onclick={() => move(-1)}><ChevronLeft /></Button>
              <Button tone="icon" label={words.next} onclick={() => move(1)}><ChevronRight /></Button>
            </div>
          {/if}
          <h1>{section === 'calendar' ? pageTitle || words.calendar : section === 'settings' ? words[settingsSection] : words[section]}</h1>
        </div>
        <div class="row top-actions">
          <Button onclick={addMedia} disabled={!api}><FileAudio /><span>{words.importMedia}</span></Button>
          {@render recordButton()}
        </div>
      </header>
      {#if connectivity || !snapshot.version && api}
        <div class="engine-message" role="status">{connectivity || words.initializing}</div>
      {/if}
      {#if section === 'calendar'}
        <div class="calendar-toolbar row spread">
          <div class="view-switch">
            {#each views as mode}<button type="button" class:active={view === mode.id}
              aria-pressed={view === mode.id} onclick={() => { view = mode.id }}>{words[mode.label]}</button>{/each}
          </div>
          <div class="row wrap calendar-actions">
            <label class="field search tag-search"><Search />
              <input type="search" bind:value={tagQuery} aria-label={words.searchMeetingTags} placeholder={words.searchMeetingTags} />
            </label>
            <label class="row small muted">{words.meetingPresentation}
              <select value={detailMode} onchange={(event) => {
                layout.detailMode = event.currentTarget.value === 'dialog' ? 'dialog' : 'side'
              }}>
                <option value="side">{words.meetingInPanel}</option>
                <option value="dialog">{words.meetingInDialog}</option>
              </select>
            </label>
          {#if snapshot.accounts.length}
            <Button tone="icon" label={words.sync} disabled={snapshot.syncing}
              onclick={() => { if (api) void act(() => api.call('sync')) }}><RefreshCw /></Button>
          {:else}<button class="text-link" type="button" onclick={() => go('settings', 'googleIntegration')}>
            {words.connect}<ArrowUpRight /></button>{/if}
          </div>
        </div>
        {#if tagSearch}
          <div class="tag-results row wrap">
            {#each tagResults as event (event.id)}
              <button type="button" data-log="calendar.tag.result" onclick={() => showCalendarEvent(event)}>
                <span>{event.title || words.noMeeting}</span>
                <small class="muted">{event.start_date ?? shortDate(event.start, locale, timeZone)}</small>
              </button>
            {:else}<small class="muted" role="status">{words.noTagMatches}</small>{/each}
          </div>
        {/if}
        {#if signInRequired.length || staleCalendars.length || snapshot.google_authorizing}
          <div class="calendar-status">
            {#if snapshot.google_authorizing && api}
              <div class="row wrap muted"><span role="status">{words.googleWaiting}</span>
                <Button onclick={() => void act(() => api.call('cancelAuthorize'))}>{words.googleCancelSignIn}</Button>
              </div>
            {/if}
            {#each signInRequired as account (account.id)}
              <div class="row wrap">
                <span role="status" title={account.email}><strong>{snapshot.settings.account_labels?.[account.id] || account.email}</strong> · {words.googleSignInRequired}</span>
                <Button disabled={!api || snapshot.google_authorizing}
                  onclick={() => signInAgain(account.id)}>{words.googleSignInAgain}</Button>
              </div>
            {/each}
            {#each staleCalendars as { calendar, updated, minutes, account } (calendar.account + '/' + calendar.id)}
              <div><strong>{snapshot.settings.calendar_labels?.[calendar.account + '/' + calendar.id] || calendar.name}</strong>{account ? ` (${snapshot.settings.account_labels?.[account.id] || account.email})` : ''} ·
                {#if updated}
                  {words.calendarStale} {syncAge(minutes)} · {words.calendarLastSynced}
                  <time datetime={updated.toISOString()}>{new Intl.DateTimeFormat(locale, {
                    dateStyle: 'short', timeStyle: 'short',
                  }).format(updated)}</time>
                {:else}{words.calendarNeverSynced}{/if}
                {#if calendar.sync_error && !account?.needs_sign_in}
                  · {calendar.sync_error === 'network' ? words.calendarNetworkError : words.calendarSyncError}
                {/if}
              </div>
            {/each}
          </div>
        {/if}
        <div class="calendar-frame" class:expanded={activeMeeting && detailMode === 'side'}>
          <div class="grid-shell">
            <CalendarGrid events={visibleEvents} jobs={snapshot.jobs}
              {locale} {words} {view} {date} {timeZone} zones={calendarZones} changed={rangeChanged}
              select={(event) => { activeMeeting = event }} />
            {#if !snapshot.accounts.length && !localEvents.length}
              <div class="calendar-empty"><CalendarDays /><span>{words.emptyCalendars}</span></div>
            {/if}
          </div>
          {#if activeMeeting && detailMode === 'side'}
            <aside class="meeting-detail stack">
              <div class="row spread">
                <h2>{activeMeeting.title || words.noMeeting}</h2>
                <Button tone="icon" label={words.close} onclick={() => { activeMeeting = undefined }}><X /></Button>
              </div>
              {#key activeMeeting.id}{@render meetingBody(activeMeeting)}{/key}
            </aside>
          {/if}
        </div>
        {#if activeMeeting && detailMode === 'dialog'}
          <Modal title={activeMeeting.title || words.noMeeting} label={words.close}
            close={() => { activeMeeting = undefined }}>
            <div class="stack">{#key activeMeeting.id}{@render meetingBody(activeMeeting)}{/key}</div>
          </Modal>
        {/if}
      {:else if section === 'settings' && api}
        <div class="scroll-pane">
          {#key settingsSection}<Settings section={settingsSection} {snapshot} {words} {api} {notice} {refresh} {signInAgain} />{/key}
        </div>
      {:else if section === 'models'}
        <div class="scroll-pane model-list">
          <p class="muted overflow">{words.paths} · {snapshot.paths.models}</p>
          {#each snapshot.models as model (model.id)}
            <div class="model-row">
              <div class="stack">
                <h3>{model.id}</h3>
                <span class="muted small" title={model.path}>{words[model.role as Message] ?? model.role}
                  {model.quantization ? ` · ${model.quantization}` : ''}
                  {model.bytes ? ' · ' + new Intl.NumberFormat(locale, { maximumFractionDigits: 1,
                    style: 'unit', unit: 'megabyte' }).format(model.bytes / 1_000_000) : ''}</span>
              </div>
              <span class:ok={model.ready} class="pill">{model.downloading ? words.downloading : model.ready ? words.installed : words.absent}</span>
              {#if model.quantization}<label class="check"><input type="radio" name="asr-model"
                checked={(snapshot.settings.model ?? snapshot.default_model) === model.id}
                onchange={() => { if (api) void act(() => api.call('preferences', { values: { model: model.id } })) }}
              />{words.used}</label>{/if}
              <Button disabled={!api || model.ready || model.downloading} onclick={() => {
                if (api) void act(() => api.call('preload', { id: model.id }))
              }}>{words.download}</Button>
            </div>
          {/each}
        </div>
      {:else if section === 'inbox' || section === 'library'}
        <div class="split">
          <div class="items">
            {#if section === 'library'}
              <div class="filters form">
                <label class="field search"><Search /><input bind:value={query} aria-label={words.searchTitle} placeholder={words.searchTitle} /></label>
                <label class="field">{words.calendar}<select bind:value={filterCalendar}>
                  <option value="">{words.allCalendars}</option>
                  {#if localEvents.length}<option value={localCalendarKey}>{words.localRecordings}</option>{/if}
                  {#each snapshot.calendars as item}
                    {@const key = item.account + '/' + item.id}
                    <option value={key}>{snapshot.settings.calendar_labels?.[key] || item.name}</option>
                  {/each}
                </select></label>
                <div class="form-grid">
                  <label class="field">{words.dateFrom}<input type="date" bind:value={from} /></label>
                  <label class="field">{words.dateTo}<input type="date" bind:value={to} /></label>
                </div>
              </div>
            {/if}
            {#each section === 'inbox' ? inbox : archive as item (item.id)}
              {@const linked = snapshot.events.find((event) => event.id === item.event_key)}
              {@const menuId = 'record-actions-' + item.id}
              <div class="record-entry" class:active={selectedJob === item.id || content?.job.id === item.id}>
                <div class="record-line">
                  <button type="button" class="record-row" data-log="recording.select" onclick={() => selectJob(item)}>
                    {#if section === 'inbox'}<FileAudio />{:else}<FileText />{/if}
                    <span><strong>{item.title}</strong><small>{shortDate(item.started, locale)} · {words[states[item.state]]}</small></span>
                  </button>
                  <button type="button" class="button icon" title={words.rowActions} aria-label={words.rowActions}
                    data-log="recording.actions" aria-haspopup="menu" popovertarget={menuId}
                    onkeydown={(event) => {
                      if (event.key === 'ArrowDown') { event.preventDefault(); event.currentTarget.click() }
                    }}><Ellipsis /></button>
                </div>
                  <div id={menuId} class="record-menu" popover="auto" role="menu" tabindex="-1" aria-label={words.rowActions}
                    ontoggle={(event) => {
                      if (event.newState === 'open') event.currentTarget.querySelector('button')?.focus()
                    }} onkeydown={recordMenuKeys}>
                    {#if linked}
                      <button type="button" role="menuitem" tabindex="-1" data-log="recording.linked-event"
                        onclick={(event) => activateRecordAction(event, () => showCalendarEvent(linked))}>
                        <CalendarDays />{words.showLinkedMeeting}
                      </button>
                    {/if}
                    {#if api}
                      <button type="button" role="menuitem" tabindex="-1" data-log="recording.reveal-source"
                        onclick={(event) => activateRecordAction(event, () => void act(() => api.reveal(item.id, 'source')))}>
                        <FolderOpen />{words.revealVideo}
                      </button>
                      {#if section === 'library'}
                        <button type="button" role="menuitem" tabindex="-1" data-log="recording.reveal-transcript"
                          onclick={(event) => activateRecordAction(event, () => void act(() => api.reveal(item.id, 'result')))}>
                          <FileText />{words.revealText}
                        </button>
                        <hr />
                        <button type="button" role="menuitem" tabindex="-1" class="transcript-danger" data-log="recording.delete-transcript"
                          onclick={(event) => activateRecordAction(event, () => askDelete(item))}>
                          <Trash2 />{words.deleteTranscript}
                        </button>
                      {:else if item.state === 'queued' || item.state === 'running'}
                        <button type="button" role="menuitem" tabindex="-1" data-log="recording.cancel"
                          onclick={(event) => activateRecordAction(event, () => void act(() => api.call('cancel', { id: item.id })))}>
                          <X />{words.cancel}
                        </button>
                      {:else}
                        <button type="button" role="menuitem" tabindex="-1" data-log="recording.transcribe"
                          onclick={(event) => activateRecordAction(event, () => void act(() => showDraft(item.id)))}>
                          <Captions />{words.transcribe}
                        </button>
                      {/if}
                    {/if}
                  </div>
              </div>
            {:else}
              <div class="empty">
                {#if section === 'inbox'}<Inbox />{:else}<Captions />{/if}
                <h2>{section === 'inbox' ? words.noInbox : words.noArchive}</h2>
                <p>{section === 'inbox' ? words.noInboxDetail : words.noArchiveDetail}</p>
              </div>
            {/each}
          </div>
          <div class="item-detail">
            {#if section === 'library' && content && api}
              {#key content.job.id}
                <TranscriptView {content} {snapshot} {locale} {words} {api} {notice} {review}
                  showMeeting={showCalendarEvent}
                  retry={() => void act(() => showDraft(content!.job.id))}
                  settings={() => go('settings')} updated={async () => {
                    await showTranscript(content!.job.id)
                    await refresh()
                  }} />
              {/key}
            {:else if section === 'inbox' && selected}
              <div class="stack job-detail">
                <h2>{selected.title}</h2>
                <p class="muted">{shortDate(selected.started, locale)} · {time(selected.started, locale)}</p>
                <span class="pill info">{words[states[selected.state]]}</span>
                {#if selected.state === 'running'}
                  <div class="row spread">
                    <p class="muted">{words[stages[selected.stage ?? 'extract']]}</p>
                    <span class="mono">{Math.round(selected.progress * 100)}%</span>
                  </div>
                  <progress value={selected.progress} max="1" aria-label={words.running}></progress>
                  {#if selected.audio_duration}
                    <p class="muted">{words.audioProcessed}
                      <span class="mono">{clockText(selected.audio_processed)} / {clockText(selected.audio_duration)}</span>
                    </p>
                  {/if}
                {/if}
                {#if selected.error}<p class="overflow">{selected.error}</p>{/if}
                {#if api && ['failed', 'cancelled'].includes(selected.state)}
                  {#key selected.id}<AudioPreview {api} id={selected.id} track={selected.track ?? undefined} {words} />{/key}
                {/if}
                <div class="row wrap">
                  {#if selected.state === 'inbox'}
                    <Button tone="primary" onclick={() => void act(() => showDraft(selected!.id))}>
                      <Captions />{words.transcribe}</Button>
                  {:else if selected.state === 'failed' || selected.state === 'cancelled'}
                    <Button tone="primary" onclick={() => void act(() => showDraft(selected!.id))}>
                      <RefreshCw />{words.retry}</Button>
                  {:else}<Button onclick={() => { if (api) void act(() => api.call('cancel', { id: selected!.id })) }}>
                    {words.cancel}
                  </Button>{/if}
                  <Button onclick={() => { if (api) void act(() => api.reveal(selected!.id, 'source')) }}>
                    <FolderOpen />{words.revealVideo}
                  </Button>
                </div>
              </div>
            {/if}
          </div>
        </div>
      {/if}
    </div>
  </div>
{/if}
{#if deleteTarget}
  <Modal title={words.deleteTranscript} label={words.close} close={() => { if (!deleting) deleteTarget = undefined }}>
    <div class="stack delete-transcript">
      <strong>{deleteTarget.title}</strong>
      <p class="muted">{words.deleteTranscriptDetail}</p>
      {#if deleteProblem}<p class="transcript-danger" role="alert">{deleteProblem}</p>{/if}
      <div class="modal-footer">
        <Button disabled={deleting} onclick={() => { deleteTarget = undefined }}>{words.cancel}</Button>
        <button type="button" class="button transcript-danger" disabled={deleting}
          onclick={() => void deleteTranscript()}>{words.deleteTranscript}</button>
      </div>
    </div>
  </Modal>
{/if}

{#if draft && api}
  <RecordingCard job={draft} {api} {locale} {words} models={snapshot.models} accounts={snapshot.accounts}
    defaultModel={snapshot.settings.model ?? snapshot.default_model} candidates={matching}
    match={(url) => { if (api) void act(async () => {
      matching = await api.call('match', { id: draft!.id, url })
    }) }} close={() => { draft = undefined }} accept={(metadata) => {
      if (!api) return
      void act(async () => {
        const id = draft!.id
        await api.call('queue', { id, metadata })
        draft = undefined
        go('inbox')
        selectedJob = id
      })
    }} />
{/if}
{#if noticeText && !tray}
  <div class:problem class="notice" role="status">
    <span>{noticeText}</span><Button tone="icon" label={words.close} onclick={() => { noticeText = '' }}><X /></Button>
  </div>
{/if}

<style>
  .workspace { height: 100%; min-height: 0; display: grid; grid-template-columns: 225px minmax(0, 1fr); }
  .workspace.sidebar-closed { grid-template-columns: minmax(0, 1fr); }
  .sidebar { display: flex; flex-direction: column; gap: 14px; overflow: auto; padding: 17px 14px 13px; background: var(--sidebar); border-right: 1px solid var(--line); }
  .identity { display: flex; gap: 11px; align-items: center; padding: 2px 3px 4px; }
  .identity strong { display: block; font-size: 17px; letter-spacing: -.035em; line-height: 1.3; }
  .mark { display: grid; place-items: center; width: 37px; height: 37px; background: var(--button); color: var(--button-ink); border-radius: 9px; }
  .mark :global(svg) { width: 21px; height: 21px; }
  nav { display: grid; gap: 3px; }
  nav button, .calendar-filter, .obs-state { border: 0; display: flex; background: transparent; align-items: center; text-align: left; }
  nav button { gap: 10px; min-height: 37px; border-radius: 7px; padding: 0 9px; color: var(--muted); width: 100%; }
  nav button span { flex: 1; }
  nav button:hover, .calendar-filter:hover, .obs-state:hover { background: var(--hover); }
  nav button.chosen { background: var(--accent-soft); color: var(--accent); font-weight: 650; }
  nav button small { background: var(--surface); color: var(--muted); padding: 2px 6px; border-radius: 5px; }
  .work-calendars h3 { font-size: 12px; }
  .calendar-filter { gap: 7px; width: 100%; min-height: 28px; padding: 2px 5px; border-radius: 6px; font-size: 12px; }
  .calendar-filter[aria-pressed=false] { color: var(--subtle); }
  .calendar-filter :global(svg) { width: 13px; height: 13px; color: var(--subtle); }
  .calendar-name, .account-switch label span { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .calendar-dot, .obs-state span { border-radius: 50%; height: 7px; width: 7px; flex: 0 0 auto; background: var(--subtle); }
  .account-group { margin-bottom: 8px; }
  .account-switch { gap: 4px; min-height: 31px; }
  .account-switch label { display: flex; align-items: center; gap: 7px; flex: 1; min-width: 0; font-size: 12px; font-weight: 650; cursor: pointer; }
  .account-switch input { margin: 0 0 0 4px; }
  .account-expand { color: var(--muted); display: grid; place-items: center; padding: 4px;
    border: 0; border-radius: 5px; background: none; }
  .account-expand:hover { background: var(--hover); }
  .account-expand[aria-expanded=true] :global(svg) { transform: rotate(90deg); }
  .account-expand :global(svg) { width: 14px; height: 14px; }
  .account-group .calendar-filter { padding-inline-start: 19px; }
  .calendar-filter:disabled { opacity: .55; cursor: default; }
  .settings-sidebar-head { display: flex; align-items: center; gap: 8px; }
  .obs-state { margin-top: auto; gap: 8px; color: var(--muted); font-size: 12px; padding: 8px 5px; border-radius: 6px; }
  .obs-state .linked { background: var(--positive); }
  .obs-state .live { background: var(--danger); }
  .work-area { display: flex; flex-direction: column; min-width: 0; height: 100%; overflow: hidden; }
  .topbar { min-height: 68px; display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 8px; padding: 11px 17px; }
  .topbar h1 { font-size: 24px; }
  .arrows { gap: 0; }
  .top-actions { flex-shrink: 0; }
  .top-actions :global(svg), .tray-panel :global(svg) { width: 15px; height: 15px; }
  .calendar-toolbar { padding: 0 17px 10px; gap: 10px; flex-wrap: wrap; }
  .calendar-actions select { font-size: 12px; }
  .tag-search { width: min(210px, 100%); }
  .tag-results { margin: 0 17px 8px; padding: 4px 0; max-height: 19vh; overflow: auto; }
  .tag-results button { display: flex; flex-wrap: wrap; gap: 4px 8px; border: 1px solid var(--line); border-radius: 5px;
    background: var(--surface); padding: 4px 7px; font-size: 12px; text-align: left; }
  .tag-results button:hover { background: var(--hover); }
  .calendar-status { margin: 0 17px 10px; display: grid; gap: 6px; font-size: 12px;
    color: var(--danger); max-height: 26vh; overflow: auto; overflow-wrap: anywhere; }
  .view-switch { display: flex; align-items: center; gap: 2px; padding: 3px; border: 1px solid var(--line); background: var(--sidebar); border-radius: 8px; }
  .view-switch button { background: none; border: 1px solid transparent; font-size: 12px; color: var(--muted); min-height: 28px; padding: 0 11px; border-radius: 5px; }
  .view-switch button.active { background: var(--surface); border-color: var(--line); color: var(--ink); font-weight: 640; }
  .view-switch button:hover:not(.active) { background: var(--hover); }
  .text-link { display: flex; align-items: center; gap: 4px; background: none; color: var(--accent); border: 0; padding: 3px 3px; font-size: 12px; font-weight: 580; }
  .text-link :global(svg) { width: 12px; height: 12px; }
  .text-link:hover { text-decoration: underline; }
  .calendar-frame { margin: 0 17px 15px; flex: 1; min-height: 0; border-radius: 10px; border: 1px solid var(--line); background: var(--surface); overflow: hidden; display: grid; grid-template-columns: minmax(0,1fr); }
  .calendar-frame.expanded { grid-template-columns: minmax(0, 1fr) minmax(220px, 310px); }
  .grid-shell { position: relative; height: 100%; min-width: 0; min-height: 0; }
  .calendar-empty { pointer-events: none; position: absolute; top: 96px; left: 50%; transform: translateX(-50%); display: flex; align-items: center; gap: 7px; max-width: 90%; padding: 8px 11px; background: var(--surface); color: var(--muted); border: 1px solid var(--line); font-size: 12px; border-radius: 7px; }
  .meeting-detail { padding: 14px; border-left: 1px solid var(--line); overflow: auto; }
  .meeting-detail h2 { font-size: 17px; overflow-wrap: anywhere; min-width: 0; }
  .scroll-pane, .split { flex: 1; min-height: 0; margin: 0 17px 15px; border-radius: 10px; border: 1px solid var(--line); background: var(--surface); overflow: auto; }
  .split { display: grid; grid-template-columns: minmax(235px, 300px) minmax(0, 1fr); overflow: hidden; }
  .items { border-right: 1px solid var(--line); overflow: auto; padding: 8px 0; }
  .item-detail { overflow: auto; }
  .filters { padding: 7px 11px 13px; border-bottom: 1px solid var(--line); }
  .search { position: relative; }
  .search :global(svg) { position: absolute; left: 8px; top: 8px; }
  .search input { padding-left: 29px; }
  .record-row { width: 100%; padding: 11px 12px; border: 0; background: transparent; text-align: left; display: flex; gap: 9px; align-items: flex-start; }
  .record-line { display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: center; padding-right: 6px; }
  .record-entry.active { background: var(--accent-soft); }
  .record-entry:has(.record-menu:popover-open) .button.icon { background: var(--hover); }
  .record-menu {
    position: fixed; position-area: bottom span-left; position-try-fallbacks: flip-block, flip-inline;
    position-visibility: anchors-visible; justify-self: end; inset: auto; margin: 4px 0;
    inline-size: max-content; min-inline-size: 182px; max-inline-size: min(250px, 95vw);
    padding: 4px; border: 1px solid var(--line-strong); border-radius: 8px; color: var(--ink);
    background: var(--surface); box-shadow: 0 8px 22px #08182826;
  }
  .record-menu:popover-open { display: grid; }
  .record-menu button { display: flex; align-items: center; gap: 8px; min-height: 31px;
    padding: 5px 8px; border: none; border-radius: 4px; background: transparent; font-size: 12px; text-align: left; }
  .record-menu button:is(:hover, :focus-visible) { background: var(--hover); }
  .record-menu button :global(svg) { width: 14px; height: 14px; flex: none; }
  .record-menu hr { width: auto; align-self: stretch; border: none; border-top: 1px solid var(--line); margin: 4px 3px; }
  .transcript-danger { color: var(--danger); }
  .record-row > span { display: grid; gap: 3px; min-width: 0; }
  .record-row strong { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .record-row small { color: var(--muted); }
  .record-row:hover { background: var(--soft); }
  .record-row :global(svg) { color: var(--accent); margin-top: 2px; }
  .job-detail, .model-list { padding: 20px; }
  .job-detail .pill { align-self: flex-start; }
  .model-row { display: flex; flex-wrap: wrap; align-items: center; padding: 13px 0; gap: 10px; border-bottom: 1px solid var(--line); }
  .model-row .stack { gap: 4px; margin-right: auto; min-width: 210px; }
  .engine-message { margin: 0 17px 8px; color: var(--muted); font-size: 12px; overflow-wrap: anywhere; }
  .notice { position: fixed; z-index: 3; bottom: 19px; right: 19px; max-width: min(420px, 75%); background: var(--surface); border: 1px solid var(--line-strong); border-radius: 9px; padding: 8px 8px 8px 13px; display: flex; align-items: center; gap: 12px; }
  .notice.problem { color: var(--danger); }
  .tray-panel { padding: 13px 15px; background: var(--surface); min-height: 100%; }
  @media(max-width: 960px) {
    .workspace { grid-template-columns: 187px minmax(0, 1fr); }
    .topbar h1 { font-size: 20px; }
    .calendar-frame.expanded { grid-template-columns: minmax(0, 1fr) 225px; }
    .sidebar { padding-left: 10px; padding-right: 10px; }
  }
</style>
