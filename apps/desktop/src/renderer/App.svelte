<script lang="ts">
  import { onMount } from 'svelte'
  import {
    ArrowUpRight, Bot, CalendarDays, Captions, ChevronLeft, ChevronRight, Circle, CircleCheck,
    FileAudio, FileText, HardDrive, Inbox, Mic, PanelLeftClose, PanelLeftOpen, Plus, RefreshCw, Search, Settings2,
    Square, Users, X,
  } from '@lucide/svelte'
  import type { BatchResult, Destination, Job, Locale, MediaInspection, Meeting, Snapshot, StudioEvent, Task, Transcript, WorkCalendar } from '../shared/contracts'
  import type { Message } from '../shared/i18n'
  import { wordsFor } from '../shared/i18n'
  import Button from './shared/ui/Button.svelte'
  import Modal from './shared/ui/Modal.svelte'
  import { dateLabel, dayKey, shortDate, time, zoneOption } from './shared/dates'
  import CalendarGrid from './features/calendar/CalendarGrid.svelte'
  import MiniCalendar from './features/calendar/MiniCalendar.svelte'
  import MeetingDetails from './features/calendar/MeetingDetails.svelte'
  import { localMeetings, localCalendarColor, localCalendarKey } from './features/calendar/localMeetings'
  import RecordingCard from './features/recording/RecordingCard.svelte'
  import InboxDetails from './features/recording/InboxDetails.svelte'
  import RecordingRow from './features/recording/RecordingRow.svelte'
  import { states } from './features/recording/jobLabels'
  import Settings from './features/settings/Settings.svelte'
  import { settingsSections, type SettingsSection } from './features/settings/sections'
  import TranscriptView from './features/library/TranscriptView.svelte'
  import PeopleView from './features/library/PeopleView.svelte'
  import { transcriptPlainText } from './features/library/transcriptText'
  import type { ExtraAction } from './entities/recording/extraAction'
  import SummaryDialog from './features/library/SummaryDialog.svelte'
  import AgentSettings from './features/agents/AgentSettings.svelte'
  import PromptWorkspace from './features/prompts/PromptWorkspace.svelte'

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
  const dictationModel = $derived(snapshot.settings.dictation_model
    ?? snapshot.models.find((item) => item.role === 'dictation' && item.ready)?.id)
  const timeZone = $derived(snapshot.settings.calendar_zone ?? 'local')
  const recording = $derived(snapshot.recording?.active ?? snapshot.obs.recording)
  const native = $derived(snapshot.recording?.backend === 'native' || (
    !snapshot.recording && snapshot.settings.capture_backend !== 'obs'
  ))
  let section = $state<'calendar' | 'inbox' | 'library' | 'people' | 'models' | 'prompts' | 'aiAgents' | 'settings'>('calendar')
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
  type DeleteTarget = { job: Job; task?: Task }
  let deleteTarget = $state<DeleteTarget>()
  let renameTarget = $state<Job>()
  let renameTitle = $state('')
  let summaryTarget = $state<Job>()
  let deleting = $state(false)
  let deleteProblem = $state('')
  let batchPreview = $state<MediaInspection[]>([])
  let batchBusy = $state(false)
  let startOpen = $state(false)
  let startTitle = $state('')
  let startPeople = $state('')
  let startEvent = $state('')
  let startDescription = $state('')
  let startLink = $state('')
  let startSuggestions = $state<Meeting[]>([])
  let activeTitle = $state('')
  let activePeople = $state('')
  let activeEvent = $state('')
  let activeMetadataId = $state('')
  let from = $state('')
  let to = $state('')
  let filterCalendar = $state('')
  let selectedJob = $state('')
  let selectedTaskId = $state('')
  let exportRequest = $state<{ id: string; nonce: number }>()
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
  let fullPending = false
  const sidebar = [
    { id: 'calendar', icon: CalendarDays }, { id: 'inbox', icon: Inbox },
    { id: 'library', icon: Captions }, { id: 'people', icon: Users }, { id: 'models', icon: HardDrive },
    { id: 'prompts', icon: FileText }, { id: 'aiAgents', icon: Bot },
    { id: 'settings', icon: Settings2 },
  ] as const
  const views = [
    { id: 'timeGridDay', label: 'day' }, { id: 'timeGridWeek', label: 'week' },
    { id: 'dayGridMonth', label: 'month' }, { id: 'listWeek', label: 'agenda' },
  ] as const
  const localEvents = $derived(localMeetings(snapshot.jobs, words.localRecordings))
  const availableCalendars = $derived(new Map(snapshot.calendars.map((item) => [item.account + '/' + item.id, item])))
  const calendarEvents = $derived([...snapshot.events, ...localEvents].filter((item) => {
    const key = item.account + '/' + item.calendar
    return !layout.hiddenAccounts?.[item.account] && calendarVisible(key, availableCalendars.get(key))
  }).map((item) => ({ ...item, color: snapshot.settings.calendar_colors?.[item.account + '/' + item.calendar] ?? item.color })))
  const tagSearch = $derived(tagQuery.trim().toLocaleLowerCase(locale))
  const archive = $derived(snapshot.jobs.filter((job) => {
    if (!job.result || !['ready', 'review'].includes(job.state)) return false
    if (!job.title.toLocaleLowerCase(locale).includes(query.toLocaleLowerCase(locale))) return false
    const key = dayKey(new Date(job.started))
    if (from && key < from || to && key > to) return false
    const event = snapshot.events.find((item) => item.id === job.event_key)
    const tags = snapshot.recording_tags?.[job.id] ?? []
    if (tagSearch && !tags.some((tag) => tag.toLocaleLowerCase(locale).includes(tagSearch))) return false
    const calendar = event ? event.account + '/' + event.calendar
      : ['file', 'native'].includes(job.origin) && !job.event_key ? localCalendarKey : ''
    return !filterCalendar || calendar === filterCalendar
  }))
  const fallbackTasks = $derived(snapshot.jobs.filter((job) =>
    ['queued', 'running', 'failed'].includes(job.state)
    || ['queued', 'running', 'failed'].includes(job.diarization_state ?? '')
  ).map((job) => ({
    id: job.id + ':transcription', job_id: job.id, kind: 'transcription' as const, title: job.title,
    started: job.started, event_key: job.event_key, state: job.state, stage: job.stage,
    progress: job.progress, audio_duration: job.audio_duration, audio_processed: job.audio_processed,
    error: job.error, result: job.result, result_available: Boolean(job.result),
    action: job.state === 'failed' ? 'retry' : ['queued', 'running'].includes(job.state) ? 'cancel' : '',
    capture_state: job.capture_state, diarization_state: job.diarization_state,
    diarization_progress: job.diarization_progress,
  })))
  const taskEntries = $derived((snapshot.tasks ?? fallbackTasks).flatMap((task) => {
    const job = snapshot.jobs.find((item) => item.id === task.job_id)
    if (!job) return []
    const open = ['queued', 'running', 'failed', 'pending'].includes(task.state)
      || ['queued', 'running', 'failed'].includes(task.diarization_state ?? '')
    return open ? [{ task, job }] : []
  }))
  const selected = $derived(snapshot.jobs.find((item) => item.id === selectedJob))
  const selectedTask = $derived.by(() => {
    if (!selected) return undefined
    const tasks = snapshot.tasks ?? fallbackTasks
    return tasks.find((task) => task.id === selectedTaskId)
      ?? tasks.find((task) => task.job_id === selected.id && (
        ['queued', 'running', 'failed', 'pending'].includes(task.state)
        || ['queued', 'running', 'failed'].includes(task.diarization_state ?? '')
      ))
  })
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

  async function refresh(light = false) {
    if (!api) return
    if (inFlight) {
      if (!light) fullPending = true
      return
    }
    inFlight = true
    try {
      const next = await api.call<Snapshot>(light ? 'liveSnapshot' : 'snapshot')
      if (light) {
        next.events = snapshot.events
        next.event_tags = snapshot.event_tags
      }
      snapshot = next
      connectivity = ''
    } catch (error) {
      connectivity = String((error as Error).message ?? error)
    } finally {
      inFlight = false
      if (fullPending) {
        fullPending = false
        void refresh()
      }
    }
  }

  function theme() {
    const choice = snapshot.settings.theme ?? 'system'
    document.documentElement.dataset.theme = choice === 'system'
      ? (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light') : choice
  }
  $effect(theme)
  $effect(() => { document.documentElement.lang = locale })
  $effect(() => { localStorage.setItem(calendarUIKey, JSON.stringify(layout)) })
  $effect(() => {
    const id = snapshot.recording?.active ? snapshot.recording.id ?? 'active' : ''
    if (id === activeMetadataId) return
    activeMetadataId = id
    const metadata = snapshot.recording?.metadata ?? {}
    activeTitle = typeof metadata.title === 'string' ? metadata.title : ''
    activePeople = Array.isArray(metadata.attendees) ? metadata.attendees.join('\n') : ''
  })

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

  function openRecordingExport(job: Job) {
    if (!api) return
    void act(async () => {
      if (content?.job.id !== job.id) await showTranscript(job.id)
      exportRequest = { id: job.id, nonce: (exportRequest?.nonce ?? 0) + 1 }
    })
  }

  async function saveRecordingMarkdown(job: Job) {
    if (!api) return
    const path = await api.choose('directory')
    if (!path) return
    const destination = await api.call<Destination>('localFolder', { path, kind: 'transcript' })
    await api.call('export', {
      id: job.id, destination: destination.id, remove_video: false, allow_cross_account: false,
    })
    notice(words.uploadStarted)
  }

  async function copyRecordingTranscript(job: Job) {
    if (!api) return
    const result = content?.job.id === job.id ? content : await api.call<Transcript>('transcript', { id: job.id })
    if (!result.segments.length) {
      notice(words.noSpeech)
      return
    }
    await navigator.clipboard.writeText(transcriptPlainText(result, words.unknown, words.speaker))
    notice(words.copied)
  }

  function recordingExtras(job: Job): ExtraAction[] {
    if (!api || !job.result) return []
    const run = (fn: () => Promise<void>) => () => { void act(fn) }
    return [
      { label: words.reviewRecording, icon: 'calendar', onclick: () => { void act(() => showDraft(job.id)) } },
      { label: words.saveMarkdown, icon: 'folderPlus', onclick: run(() => saveRecordingMarkdown(job)) },
      { label: words.exportFiles, icon: 'folder', onclick: () => openRecordingExport(job) },
      { label: words.copyTranscript, icon: 'copy', onclick: run(() => copyRecordingTranscript(job)) },
      { label: words.who, icon: 'user', onclick: () => { void act(() => showTranscript(job.id, true)) } },
    ]
  }

  function receive(event: StudioEvent) {
    switch (event.event) {
      case 'dictationModels': if (!tray) go('models'); break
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
    const interval = setInterval(() => { clock = Date.now(); if (!document.hidden) void refresh(true) }, 2600)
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
    if (next !== 'inbox') {
      selectedJob = ''
      selectedTaskId = ''
    }
  }
  async function saveActiveMetadata() {
    if (!api) return
    await act(() => api.call('recordMetadata', { metadata: {
      title: activeTitle.trim(), event_key: activeEvent,
      attendees: activePeople.split(/[\n;]+/).map((value) => value.trim()).filter(Boolean),
    }}))
    notice(words.saved)
  }

  function openStartDialog() {
    const now = Date.now()
    startSuggestions = snapshot.events
      .filter((event) => !event.all_day && Date.parse(event.start) <= now && now <= Date.parse(event.end))
      .sort((a, b) => Date.parse(a.start) - Date.parse(b.start))
      .slice(0, 3)
    const first = startSuggestions[0]
    startEvent = first?.id ?? ''
    startTitle = first?.title ?? ''
    startPeople = first?.attendees.join('\n') ?? ''
    startDescription = first?.description ?? ''
    startLink = first?.meeting_url ?? ''
    startOpen = true
  }

  function fillStartEvent(id: string) {
    startEvent = id
    const meeting = startSuggestions.find((item) => item.id === id)
    startTitle = meeting?.title ?? ''
    startPeople = meeting?.attendees.join('\n') ?? ''
    startDescription = meeting?.description ?? ''
    startLink = meeting?.meeting_url ?? ''
  }

  function startRecordingWithMetadata() {
    if (!api || busy) return
    busy = true
    const metadata = {
      event_key: startEvent || null, title: startTitle.trim(), description: startDescription.trim(),
      meeting_url: startLink.trim(),
      attendees: startPeople.split(/[\n;]+/).map((value) => value.trim()).filter(Boolean),
    }
    void act(async () => {
      await api.call('recordStart', { metadata })
      startOpen = false
    }).finally(() => { busy = false })
  }

  function toggleRecord() {
    if (!api || busy) return
    if (!recording) {
      openStartDialog()
      return
    }
    busy = true
    void act(() => api.call('recordStop'))
      .finally(() => { busy = false })
  }
  function addMedia() {
    if (!api) return
    void act(async () => {
      const media = await api.chooseMany('media')
      if (!media.length) return
      if (media.length === 1) {
        const job = await api.call<Job>('importMedia', { media: media[0] })
        go('inbox')
        await showDraft(job.id)
        return
      }
      batchPreview = await api.call<MediaInspection[]>('inspectMediaBatch', { paths: media })
    })
  }
  async function submitBatch() {
    if (!api || batchBusy) return
    batchBusy = true
    try {
      const result = await api.call<BatchResult>('submitTranscriptionBatch', {
        paths: batchPreview.filter((item) => !item.error).map((item) => item.path), metadata: {},
      })
      batchPreview = []
      go('inbox')
      notice(result.results.some((item) => item.error) ? words.failed : words.queuedExternal,
        result.results.some((item) => item.error))
    } finally { batchBusy = false; await refresh() }
  }
  async function recordMeeting(meeting: Meeting) {
    if (!api) return
    await api.call('recordStart', { metadata: {
      event_key: meeting.id, title: meeting.title, description: meeting.description,
      attendees: meeting.attendees, meeting_url: meeting.meeting_url, summarize: false,
    }})
    activeMeeting = undefined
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

  function openRecording(job: Job) {
    activeMeeting = undefined
    if (job.result && ['review', 'ready'].includes(job.state)) {
      void act(() => showTranscript(job.id))
    } else if (['inbox', 'failed', 'cancelled'].includes(job.state)) {
      void act(() => showDraft(job.id))
    } else {
      go('inbox')
      selectedJob = job.id
      selectedTaskId = ''
    }
  }

  function selectJob(job: Job, task?: Task) {
    if (section === 'inbox') {
      selectedJob = job.id
      selectedTaskId = task?.id ?? ''
    } else void act(() => showTranscript(job.id))
  }

  function askRename(job: Job) {
    renameTarget = job
    renameTitle = job.title
  }

  async function saveRename() {
    const target = renameTarget
    const title = renameTitle.trim()
    if (!api || !target || !title) return
    await act(async () => {
      await api.call('linkMeeting', { id: target.id, metadata: { title } })
      if (content?.job.id === target.id) content = await api.call<Transcript>('transcript', { id: target.id })
      renameTarget = undefined
      notice(words.saved)
    })
  }

  function askDelete(job: Job, task?: Task) {
    deleteProblem = ''
    deleteTarget = { job, task }
  }

  function deleteDetail(target: DeleteTarget) {
    if (!target.task) return words.deleteTranscriptDetail
    if (target.task.kind === 'summary') return words.deleteSummaryTaskDetail
    if (target.task.diarization_state === 'failed') return words.deleteDiarizationTaskDetail
    return words.deleteTranscriptionTaskDetail
  }

  async function deleteTranscript() {
    if (!api || !deleteTarget || deleting) return
    const target = deleteTarget
    const id = target.job.id
    deleting = true
    deleteProblem = ''
    try {
      if (target.task) await api.deleteTask(target.task.id)
      else await api.removeTranscript(id)
      if (content?.job.id === id) content = undefined
      deleteTarget = undefined
      await refresh()
      notice(target.task ? words.taskDeleted : words.transcriptDeleted)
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
    importRecording={importMeetingRecording} recordMeeting={recordMeeting}
    tags={snapshot.event_tags?.[meeting.id] ?? []}
    recordings={related} openRecording={openRecording}
    recordingLabel={(job) => words[states[job.state]]}
    saveTags={async (tags) => {
      if (!api) return
      const saved = await api.call<string[]>('setEventTags', { id: meeting.id, tags })
      snapshot.event_tags = { ...snapshot.event_tags, [meeting.id]: saved }
    }} />
{/snippet}

{#if tray}
  <div class="tray-panel stack">
    <div class="row spread"><strong>{words.appName}</strong><span class:ok={native || snapshot.obs.connected} class="pill">
      {recording ? words.recording : native ? words.nativeSource : snapshot.obs.connected ? words.obsReady : words.obsWaiting}
    </span></div>
    <p class="muted small">{noticeText || (native ? words.readyForRecording : words.trayHint)}</p>
    {@render recordButton()}
    {#if recording}
      <form class="stack" onsubmit={(event) => { event.preventDefault(); void saveActiveMetadata() }}>
        <label class="field">{words.pickEvent}<select bind:value={activeEvent}>
          <option value="">{words.noMatch}</option>
          {#each snapshot.events as event}<option value={event.id}>{time(event.start, locale)} · {event.title || words.noMeeting}</option>{/each}
        </select></label>
        <label class="field">{words.title}<input bind:value={activeTitle} maxlength="160" /></label>
        <label class="field">{words.attendees}<textarea rows="2" bind:value={activePeople}></textarea></label>
        <Button type="submit" disabled={!api}>{words.save}</Button>
      </form>
    {/if}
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
            {#if item.id === 'inbox' && taskEntries.length}<small>{taskEntries.length}</small>{/if}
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
          <Button label={words.dictation} tone="icon" disabled={!api || recording}
            onclick={() => { if (api) void act(() => api.dictation('open')) }}><Mic /></Button>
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
            <CalendarGrid events={calendarEvents} jobs={snapshot.jobs}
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
      {:else if section === 'people' && api}
        <div class="scroll-pane">
          <PeopleView {api} {words} {locale} openRecording={(id) => void act(() => showTranscript(id))} />
        </div>
      {:else if (section === 'prompts' || section === 'aiAgents') && api}
        <div class="scroll-pane">
          {#if section === 'prompts'}<PromptWorkspace {api} {words} />{:else}<AgentSettings {api} {words} />{/if}
        </div>
      {:else if section === 'settings' && api}
        <div class="scroll-pane">
          {#key settingsSection}<Settings section={settingsSection} {snapshot} {words} {api} {notice} {refresh} {signInAgain} />{/key}
        </div>
      {:else if section === 'models'}
        <div class="scroll-pane model-list">
          <p class="muted overflow">{words.paths} · {snapshot.paths.models}</p>
          {#each snapshot.models as model, index (model.id)}
            {#if index === 0}<h2 class="model-heading">{words.speechModels}</h2>{/if}
            {#if model.role === 'segmentation'}<h2 class="model-heading">{words.diarizationModels}</h2>{/if}
            {#if model.role === 'dictation' && snapshot.models[index - 1]?.role !== 'dictation'}
              <h2 class="model-heading">{words.dictationModels}</h2>
            {/if}
            <div class="model-row">
              <div class="stack">
                <h3>{model.label ?? model.id}</h3>
                <span class="muted small" title={model.path}>{words[model.role as Message] ?? model.role}
                  {model.quantization ? ` · ${model.quantization}` : ''}
                  {model.bytes ? ' · ' + new Intl.NumberFormat(locale, { maximumFractionDigits: 1,
                    style: 'unit', unit: 'megabyte' }).format(model.bytes / 1_000_000) : ''}</span>
              </div>
              <span class:ok={model.ready} class="pill">{model.downloading ? words.downloading : model.ready ? words.installed : words.absent}</span>
              {#if model.role === 'dictation'}<label class="check"><input type="radio" name="dictation-model"
                disabled={!model.ready || model.downloading}
                checked={dictationModel === model.id}
                onchange={() => { if (api) void act(() => api.call('preferences', { values: { dictation_model: model.id } })) }}
              />{words.used}</label>
              {:else if model.quantization}<label class="check"><input type="radio" name="asr-model"
                checked={(snapshot.settings.model ?? snapshot.default_model) === model.id}
                onchange={() => { if (api) void act(() => api.call('preferences', { values: { model: model.id } })) }}
              />{words.used}</label>{/if}
              <Button disabled={!api || model.downloading || (model.ready && model.role !== 'dictation')} onclick={() => {
                if (api) void act(() => api.call('preload', { id: model.id }))
              }}>{model.role === 'dictation' && model.ready ? words.dictationRepair : words.download}</Button>
            </div>
          {/each}
        </div>
      {:else if section === 'inbox' || section === 'library'}
        <div class="split">
          <div class="items">
            {#if section === 'library'}
              <div class="filters form">
                <label class="field search"><Search /><input bind:value={query} aria-label={words.searchTitle} placeholder={words.searchTitle} /></label>
                <label class="field search"><Search /><input bind:value={tagQuery} aria-label={words.searchRecordingTags}
                  placeholder={words.searchRecordingTags} /></label>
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
            {#each section === 'inbox' ? taskEntries : archive.map((job) => ({ job, task: undefined as Task | undefined })) as entry (entry.task?.id ?? entry.job.id)}
              {@const item = entry.job}
              {@const linked = snapshot.events.find((event) => event.id === item.event_key)}
              <RecordingRow {item} task={entry.task} {section} {linked} {api} {words} {locale} {act}
                tags={snapshot.recording_tags?.[item.id] ?? []}
                active={selectedJob === item.id || content?.job.id === item.id}
                select={() => selectJob(item, entry.task)} showMeeting={showCalendarEvent}
                summarize={() => { summaryTarget = item }} remove={() => askDelete(item, entry.task)}
                transcribe={() => showDraft(item.id)} rename={() => askRename(item)}
                extra={section === 'library' ? recordingExtras(item) : []}
                summaryRunning={snapshot.summaries?.[item.id]?.status === 'running'} />
            {:else}
              <div class="empty">
                {#if section === 'inbox'}<Inbox />{:else}<Captions />{/if}
                <h2>{section === 'inbox' ? words.noInbox : words.noArchive}</h2>
                <p>{section === 'inbox' ? words.noInboxDetail
                  : tagSearch ? words.noRecordingTagMatches : words.noArchiveDetail}</p>
              </div>
            {/each}
          </div>
          <div class="item-detail">
            {#if section === 'library' && content && api}
              {#key content.job.id}
                <TranscriptView {content} {snapshot} {locale} {words} {api} {notice} {review}
                  showMeeting={showCalendarEvent} extra={recordingExtras(content.job)} {exportRequest}
                  summarize={() => { summaryTarget = content!.job }}
                  removeTranscript={() => askDelete(content!.job)} rename={() => askRename(content!.job)}
                  retry={() => void act(() => showDraft(content!.job.id))}
                  settings={() => go('settings')} updated={async () => {
                    await showTranscript(content!.job.id)
                    await refresh()
                  }} />
              {/key}
            {:else if section === 'inbox' && selected}
              <InboxDetails {selected} task={selectedTask} {api} {snapshot} {words} {locale} {act}
                transcribe={() => showDraft(selected.id)} showMeeting={showCalendarEvent}
                remove={() => askDelete(selected, selectedTask)} rename={() => askRename(selected)} />
            {:else}
              <div class="empty detail-empty">
                {#if section === 'inbox'}<Inbox />{:else}<Captions />{/if}
                <h2>{words.chooseRecording}</h2>
                <p>{words.chooseRecordingDetail}</p>
              </div>
            {/if}
          </div>
        </div>
      {/if}
    </div>
  </div>
{/if}
{#if batchPreview.length}
  <Modal title={words.importMedia} label={words.close} close={() => { if (!batchBusy) batchPreview = [] }}>
    <div class="stack">
      {#each batchPreview as item (item.path)}
        <div class="row spread small">
          <span class="overflow">{item.name}</span>
          {#if item.error}<span class="transcript-danger">{item.error}</span>
          {:else}<span class="muted">{shortDate(item.started ?? '', locale)} · {time(item.started ?? '', locale)}</span>{/if}
        </div>
      {/each}
      <div class="modal-footer">
        <Button disabled={batchBusy} onclick={() => { batchPreview = [] }}>{words.cancel}</Button>
        <Button tone="primary" disabled={batchBusy || batchPreview.every((item) => item.error)}
          onclick={() => void submitBatch()}><Captions />{words.transcribe}</Button>
      </div>
    </div>
  </Modal>
{/if}

{#if renameTarget}
  <Modal title={words.renameRecording} label={words.close} close={() => { renameTarget = undefined }}>
    <form class="form" onsubmit={(event) => { event.preventDefault(); void saveRename() }}>
      <label class="field">{words.title}
        <input bind:value={renameTitle} required maxlength="160" />
      </label>
      <div class="modal-footer">
        <Button onclick={() => { renameTarget = undefined }}>{words.cancel}</Button>
        <Button type="submit" tone="primary" disabled={!renameTitle.trim()}>{words.save}</Button>
      </div>
    </form>
  </Modal>
{/if}

{#if deleteTarget}
  <Modal title={deleteTarget.task ? words.deleteTask : words.deleteTranscript} label={words.close}
    close={() => { if (!deleting) deleteTarget = undefined }}>
    <div class="stack delete-transcript">
      <strong>{deleteTarget.job.title}</strong>
      {#if deleteTarget.task}<small class="muted">{deleteTarget.task.kind === 'summary' ? words.summaryTask : words.transcriptTask}</small>{/if}
      <p class="muted">{deleteDetail(deleteTarget)}</p>
      {#if deleteProblem}<p class="transcript-danger" role="alert">{deleteProblem}</p>{/if}
      <div class="modal-footer">
        <Button disabled={deleting} onclick={() => { deleteTarget = undefined }}>{words.cancel}</Button>
        <button type="button" class="button transcript-danger" disabled={deleting}
          onclick={() => void deleteTranscript()}>{deleteTarget.task ? words.deleteTask : words.deleteTranscript}</button>
      </div>
    </div>
  </Modal>
{/if}

{#if summaryTarget && api}
  <SummaryDialog job={summaryTarget} {api} {words} close={() => { summaryTarget = undefined }}
    started={() => { summaryTarget = undefined; notice(words.summarySubmitted); void refresh() }}
    configure={() => { summaryTarget = undefined; go('aiAgents') }} />
{/if}

{#if startOpen && api}
  <Modal title={words.startRecording} label={words.close} close={() => { startOpen = false }}>
    <form class="form" onsubmit={(event) => { event.preventDefault(); startRecordingWithMetadata() }}>
      <label class="field">{words.pickEvent}
        <select value={startEvent} onchange={(event) => fillStartEvent(event.currentTarget.value)}>
          <option value="">{words.noMatch}</option>
          {#each startSuggestions as item}
            <option value={item.id}>{time(item.start, locale)} · {item.title || words.noMeeting} · {item.calendar_name}</option>
          {/each}
        </select>
      </label>
      <label class="field">{words.title}<input bind:value={startTitle} maxlength="160" /></label>
      <label class="field">{words.attendees}<textarea rows="3" bind:value={startPeople}></textarea></label>
      <div class="modal-footer">
        <Button onclick={() => { startOpen = false }}>{words.cancel}</Button>
        <Button type="submit" tone="primary" disabled={busy}><Circle fill="currentColor" />{words.startRecording}</Button>
      </div>
    </form>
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
        if (metadata.event_key === 'local') {
          await api.call('linkMeeting', { id, metadata })
          metadata = { ...metadata, event_key: 'local:' + id }
        }
        await api.call('linkMeeting', { id, metadata })
        if (!['ready', 'review', 'queued', 'running'].includes(draft!.state)) await api.call('queue', { id, metadata })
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
  .sidebar { display: flex; flex-direction: column; gap: 14px; overflow: auto; padding: 17px 16px 13px; background: var(--sidebar); border-right: 1px solid var(--line); }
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
  .detail-empty { min-height: 100%; align-content: center; padding: 40px 24px; }
  .filters { padding: 7px 11px 13px; border-bottom: 1px solid var(--line); }
  .search { position: relative; }
  .search :global(svg) { position: absolute; left: 8px; top: 8px; }
  .search input { padding-left: 29px; }
  .model-list { padding: 20px; }
  .model-heading { margin: 18px 0 0; font-size: 0.95rem; color: var(--muted); }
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
  }
</style>
