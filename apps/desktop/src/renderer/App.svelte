<script lang="ts">
  import { calendarCopies, preferredCalendarCopy } from './entities/meeting/calendarCopies'
  import { calendarSource, calendarSourceLabel } from './entities/meeting/calendarSource'
  import { onMount, setContext } from 'svelte'
  import {
    ArrowUpRight, Bot, CalendarDays, CalendarPlus, Captions, ChevronLeft, ChevronRight, Circle, CircleCheck,
    FileText, HardDrive, Inbox, PanelLeftClose, PanelLeftOpen, Plus, Search, Settings2,
    Square, Users, X, Cloud,
  } from '@lucide/svelte'
  import type { BatchResult, Job, Locale, MediaInspection, Meeting, Snapshot, StudioEvent, Task, Transcript, WorkCalendar } from '../shared/contracts'
  import { wordsFor } from '../shared/i18n'
  import Button from './shared/ui/Button.svelte'
  import Modal from './shared/ui/Modal.svelte'
  import { dateLabel, dayKey, shortDate, time, zoneOption } from './shared/dates'
  import { applyTheme } from './shared/theme'
  import { audioOutput } from './shared/audioOutput'
  import CalendarGrid from './entities/calendar/CalendarGrid.svelte'
  import CalendarEventDialog from './features/calendar/CalendarEventDialog.svelte'
  import CalendarSyncStatus from './features/calendar/CalendarSyncStatus.svelte'
  import MiniCalendar from './features/calendar/MiniCalendar.svelte'
  import MeetingDetails from './features/calendar/MeetingDetails.svelte'
  import MeetingPresentation from './features/calendar/MeetingPresentation.svelte'
  import WorkspaceActions from './WorkspaceActions.svelte'
  import { localMeetings, localCalendarColor, localCalendarKey } from './features/calendar/localMeetings'
  import RecordingCard from './features/recording/RecordingCard.svelte'
  import CallStatus from './features/recording/CallStatus.svelte'
  import InboxDetails from './features/recording/InboxDetails.svelte'
  import RecordingRow from './features/recording/RecordingRow.svelte'
  import TagPicker from './entities/recording/TagPicker.svelte'
  import { distinctTags, tagKey } from './entities/recording/tagSelection'
  import { states } from './features/recording/jobLabels'
  import Settings from './features/settings/Settings.svelte'
  import { settingsSections, type SettingsSection } from './features/settings/sections'
  import TranscriptView from './features/library/TranscriptView.svelte'
  import PeopleView from './features/library/PeopleView.svelte'
  import SummaryDialog from './features/library/SummaryDialog.svelte'
  import AgentSettings from './features/agents/AgentSettings.svelte'
  import PromptWorkspace from './features/prompts/PromptWorkspace.svelte'
  import ModelCatalog from './features/models/ModelCatalog.svelte'
  import Archive from './features/archive/Archive.svelte'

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
  setContext(audioOutput, () => snapshot.settings.audio_output ?? '')
  const timeZone = $derived(snapshot.settings.calendar_zone ?? 'local')
  const recording = $derived(snapshot.recording?.active ?? snapshot.obs.recording)
  const meetingPanel = $derived(snapshot.recording?.active ? snapshot.recording.panel : undefined)
  const recordingSource = $derived(snapshot.recording?.backend === 'obs' ? 'OBS'
    : snapshot.recording?.mode === 'microphone' ? words.captureMicrophone
    : snapshot.recording?.loopback ? words.captureWindowsLoopback : words.captureScreen)
  const native = $derived(snapshot.recording?.backend === 'native' || (
    !snapshot.recording && snapshot.settings.capture_backend !== 'obs'
  ))
  let section = $state<'calendar' | 'inbox' | 'library' | 'archive' | 'people' | 'models' | 'prompts' | 'aiAgents' | 'settings'>('calendar')
  let settingsSection = $state<SettingsSection>('calendars')
  let settingsReturn: Exclude<typeof section, 'settings'> = 'calendar'
  let harnessToConfigure = $state('')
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
  let detailMode = $derived(layout.detailMode ?? 'dialog')
  let view = $state('timeGridWeek')
  let date = $state(new Date())
  let pageTitle = $state('')
  let lastSync = ''
  let activeMeeting = $state<Meeting>()
  let calendarAction = $state<'create' | 'copy' | 'update' | 'delete' | 'link'>()
  const calendarAccounts = $derived(snapshot.calendar_accounts ?? snapshot.accounts)
  const disconnectedAccounts = $derived(new Set(calendarAccounts
    .filter((item) => item.calendar_connected === false).map((item) => item.id)))
  const connectedAccounts = $derived(calendarAccounts.filter((item) => !disconnectedAccounts.has(item.id)))
  const connectedCalendars = $derived(snapshot.calendars.filter((item) => item.connected !== false))
  const presentedMeeting = $derived(activeMeeting
    ? snapshot.events.find((item) => item.id === activeMeeting?.id) ?? activeMeeting : undefined)
  const calendarZones = $derived(Object.fromEntries(snapshot.calendars.map((item) => {
    const key = item.account + '/' + item.id
    return [key, snapshot.settings.calendar_zones?.[key] ?? item.timeZone ?? timeZone]
  })))
  const eventZone = $derived(activeMeeting
    ? calendarZones[activeMeeting.account + '/' + activeMeeting.calendar] ?? timeZone : timeZone)
  let draft = $state<Job>()
  let draftAssociation = $state(false)
  let matching = $state<Meeting[]>([])
  let content = $state<Transcript>()
  let materialFocus = $state<'recording' | 'transcript' | 'summary'>()
  let review = $state<number>()
  let query = $state('')
  let selectedTags = $state<string[]>([])
  type DeleteTarget = { job: Job; task?: Task; recording: boolean }
  let deleteTarget = $state<DeleteTarget>()
  let deleteSource = $state(false)
  let mergeTarget = $state<Job>()
  let mergeOtherId = $state('')
  let mergeTitle = $state('')
  let mergeReversed = $state(false)
  let merging = $state(false)
  let mergeProblem = $state('')
  const mergeOther = $derived(snapshot.jobs.find((job) => job.id === mergeOtherId))
  let renameTarget = $state<Job>()
  let renameTitle = $state('')
  let summaryTarget = $state<Job>()
  let deleting = $state(false)
  let deleteProblem = $state('')
  let batchPreview = $state<MediaInspection[]>([])
  let batchBusy = $state(false)
  let startOpen = $state(false)
  let browserRequest = $state<{ id: string }>()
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
  let tagTarget = $state<Job>()
  let noticeText = $state('')
  let problem = $state(false)
  let timeout: ReturnType<typeof setTimeout>
  let busy = $state(false)
  let clock = $state(Date.now())
  let inFlight = false
  let fullPending = false
  const sidebar = [
    { id: 'calendar', icon: CalendarDays }, { id: 'inbox', icon: Inbox },
    { id: 'library', icon: Captions }, { id: 'archive', icon: Cloud },
    { id: 'people', icon: Users }, { id: 'models', icon: HardDrive },
    { id: 'prompts', icon: FileText }, { id: 'aiAgents', icon: Bot },
    { id: 'settings', icon: Settings2 },
  ] as const
  const views = [
    { id: 'timeGridDay', label: 'day' }, { id: 'timeGridWeek', label: 'week' },
    { id: 'dayGridMonth', label: 'month' }, { id: 'listWeek', label: 'agenda' },
  ] as const
  const localEvents = $derived(localMeetings(snapshot.jobs, words.localRecordings))
  const availableCalendars = $derived(new Map(snapshot.calendars.map((item) => [item.account + '/' + item.id, item])))
  const eventCopies = $derived(calendarCopies([...snapshot.events, ...localEvents]))
  const calendarEvents = $derived([...eventCopies.values()].flatMap((copies) => {
    const visible = copies.filter((item) => {
      const key = item.account + '/' + item.calendar
      const calendar = availableCalendars.get(key)
      return !item.calendar_removed && !disconnectedAccounts.has(item.account) && calendar?.connected !== false
        && !layout.hiddenAccounts?.[item.account] && calendarVisible(key, calendar)
    })
    const primary = visible.filter((item) => availableCalendars.get(item.account + '/' + item.calendar)?.primary)
    const item = preferredCalendarCopy(primary.length ? primary : visible)
    return item ? [{ ...item, copy_ids: copies.map((copy) => copy.id),
      color: snapshot.settings.calendar_colors?.[item.account + '/' + item.calendar] ?? item.color }] : []
  }))
  const calendarSources = $derived(Object.fromEntries(calendarEvents.map((event) =>
    [event.id, calendarSourceLabel(eventSource(event), false)])))

  function eventSource(event: Meeting) {
    const key = event.account + '/' + event.calendar
    return calendarSource(availableCalendars.get(key), calendarAccounts.find((row) => row.id === event.account),
      snapshot.calendar_plugins ?? [], event, snapshot.settings.calendar_labels?.[key],
      snapshot.settings.account_labels?.[event.account])
  }

  function syncedCopies(event: Meeting) {
    return (eventCopies.get(event.occurrence ?? event.id) ?? []).filter((copy) => !copy.calendar_removed
      && !copy.local_job_id && !disconnectedAccounts.has(copy.account)
      && availableCalendars.get(copy.account + '/' + copy.calendar)?.connected !== false)
  }
  const libraryRecordings = $derived(snapshot.jobs.filter((job) =>
    job.result && ['ready', 'review'].includes(job.state)))
  const recordingTagOptions = $derived(distinctTags(libraryRecordings.flatMap((job) =>
    snapshot.recording_tags?.[job.id] ?? [])))
  const tagCatalog = $derived(distinctTags([
    ...(snapshot.tag_catalog ?? []), ...Object.values(snapshot.recording_tags ?? {}).flat(),
    ...Object.values(snapshot.event_tags ?? {}).flat(),
  ]))
  const selectedTagKeys = $derived(selectedTags.map(tagKey))
  const archive = $derived(libraryRecordings.filter((job) => {
    if (!job.title.toLocaleLowerCase(locale).includes(query.toLocaleLowerCase(locale))) return false
    const key = dayKey(new Date(job.started))
    if (from && key < from || to && key > to) return false
    const event = snapshot.events.find((item) => item.id === job.event_key)
    const tags = new Set((snapshot.recording_tags?.[job.id] ?? []).map(tagKey))
    if (selectedTagKeys.some((key) => !tags.has(key))) return false
    const calendar = event ? event.account + '/' + event.calendar
      : ['file', 'native'].includes(job.origin) && !job.event_key ? localCalendarKey : ''
    return !filterCalendar || calendar === filterCalendar
  }))
  const fallbackTasks = $derived(snapshot.jobs.filter((job) =>
    ['queued', 'running', 'failed', 'cancelled'].includes(job.state)
    || ['queued', 'running', 'failed', 'cancelled'].includes(job.diarization_state ?? '')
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
    const open = ['queued', 'running', 'failed', 'pending', 'cancelling', 'cancelled'].includes(task.state)
      || ['queued', 'running', 'failed', 'cancelled'].includes(task.diarization_state ?? '')
    return open ? [{ task, job }] : []
  }))
  const taskJobIds = $derived(new Set(taskEntries.map(({ job }) => job.id)))
  const pendingRecordings = $derived(snapshot.jobs.filter((job) => job.state === 'inbox' && !taskJobIds.has(job.id)))
  const selected = $derived(snapshot.jobs.find((item) => item.id === selectedJob))
  const selectedTask = $derived.by(() => {
    if (!selected) return undefined
    return taskEntries.find(({ task }) => task.id === selectedTaskId)?.task
      ?? (selectedTaskId ? undefined : taskEntries.find(({ job }) => job.id === selected.id)?.task)
  })
  const related = $derived.by(() => {
    const meeting = presentedMeeting
    if (!meeting) return []
    const ids = eventCopies.get(meeting.occurrence ?? meeting.id)?.map((copy) => copy.id) ?? [meeting.id]
    return snapshot.jobs.filter((item) =>
      item.id === meeting.local_job_id || (item.event_key && ids.includes(item.event_key)))
  })
  const uiLabels = $derived(new Map(Object.entries(words).map(([key, value]) => [value, key])))
  const elapsedSeconds = $derived.by(() => {
    if (snapshot.recording?.elapsed !== undefined) return Math.floor(snapshot.recording.elapsed)
    const started = snapshot.recording?.started ?? snapshot.obs.started
    const since = started ? new Date(started).getTime() : clock
    return Math.max(0, Math.floor((clock - since) / 1000))
  })
  const elapsed = $derived([Math.floor(elapsedSeconds / 60), elapsedSeconds % 60]
    .map((value) => String(value).padStart(2, '0')).join(':'))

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
      if (filterCalendar && filterCalendar !== localCalendarKey
        && !next.calendars.some((item) => item.account + '/' + item.id === filterCalendar)) {
        filterCalendar = ''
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
    applyTheme(snapshot.settings.theme)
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

  async function showDraft(id: string, url = '', association = false) {
    if (!api) return
    const fresh = await api.call<Snapshot>('snapshot')
    snapshot = fresh
    const job = fresh.jobs.find((item) => item.id === id)
    if (!job) return
    matching = await api.call<Meeting[]>('match', { id, url })
    const linked = fresh.events.find((item) => item.id === job.event_key)
    if (linked && !matching.some((item) => item.id === linked.id)) matching = [linked, ...matching]
    draftAssociation = association
    draft = job
  }

  async function showTranscript(id: string, nameVoices = false) {
    if (!api) return
    materialFocus = undefined
    const result = await api.call<Transcript>('transcript', { id })
    review = nameVoices ? (review ?? 0) + 1 : undefined
    content = result
    section = 'library'
  }

  async function renameTag(old: string, next: string) {
    if (!api) return
    const result = await api.call<{ tag: string }>('renameRecordingTag', { old, new: next })
    selectedTags = distinctTags(selectedTags.map((tag) => tagKey(tag) === tagKey(old) ? result.tag : tag))
    await refresh()
  }

  function openRecordingExport(job: Job) {
    if (!api) return
    void act(async () => {
      if (content?.job.id !== job.id) await showTranscript(job.id)
      exportRequest = { id: job.id, nonce: (exportRequest?.nonce ?? 0) + 1 }
    })
  }

  function receive(event: StudioEvent) {
    switch (event.event) {
      case 'browserCallRequested':
        if (event.data.id && !event.data.recording) browserRequest = { id: event.data.id }
        break
      case 'dictationModels': if (!tray) go('models'); break
      case 'dictationSettings': if (!tray) go('settings', 'dictationSetup'); break
      case 'modelImported': notice(words.modelImported); break
      case 'recorded':
        if (!tray && event.data.id) void act(() => showDraft(event.data.id!))
        break
      case 'transcribed':
        if (!tray && event.data.id && !draft) {
          const id = event.data.id
          if (content?.job.id === id && api) void act(async () => {
            const latest = await api.call<Transcript>('transcript', { id })
            if (content?.job.id === id) content = latest
          })
          else if (section === 'calendar' || section === 'inbox' && selectedJob === id
            && !selectedTaskId.endsWith(':summary')) void act(() => showTranscript(id, event.data.review))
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
      case 'summaryReady':
        if (selectedTaskId === event.data.id + ':summary') {
          selectedJob = ''
          selectedTaskId = ''
        }
        if (!tray) notice(words.summaryReady)
        break
      case 'exported':
        if (content && api && content.job.id === event.data.id) void act(async () => {
          content = await api.call<Transcript>('transcript', { id: event.data.id })
        })
        notice(words.uploadDone)
        break
      case 'speakerRecognition': {
        const id = event.data.id
        if (content?.job.id === id && api && id) void act(async () => {
          const latest = await api.call<Transcript>('transcript', { id })
          if (content?.job.id === id) content = latest
        })
        notice(event.data.message || words.recognizedSpeakers, !!event.data.message)
        break
      }
      case 'failure':
        if (content && api && content.job.id === event.data.id) {
          const id = content.job.id
          void act(async () => {
            const latest = await api.call<Transcript>('transcript', { id })
            if (content?.job.id === id) content = latest
          })
        }
        notice(event.data.message ?? words.failed, true)
        break
      case 'googleAuthFailed': notice(event.data.message ?? words.failed, true); break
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
    harnessToConfigure = ''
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
    const active = snapshot.events.filter((event) => !event.all_day
      && Date.parse(event.start) <= now && now <= Date.parse(event.end))
    startSuggestions = [...calendarCopies(active).values()].map(preferredCalendarCopy)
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
    activeMeeting = { ...event,
      copy_ids: eventCopies.get(event.occurrence ?? event.id)?.map((copy) => copy.id) }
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

  function openMeetingMaterial(job: Job, destination: 'library' | 'recording' | 'transcript' | 'summary') {
    if (!api) return
    if (!job.result || !['review', 'ready'].includes(job.state)) {
      openRecording(job)
      return
    }
    activeMeeting = undefined
    query = from = to = filterCalendar = ''
    selectedTags = []
    void act(async () => {
      await showTranscript(job.id)
      if (destination !== 'library') materialFocus = destination
    })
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

  function canDiscard(job: Job) {
    return !snapshot.tasks?.some((task) => task.job_id === job.id
      && ['queued', 'running', 'cancelling'].includes(task.state))
      && !['queued', 'running'].includes(job.state)
  }

  function askDelete(job: Job, task?: Task, recording = false) {
    deleteProblem = ''
    deleteSource = false
    deleteTarget = { job, task, recording }
  }

  function deleteDetail(target: DeleteTarget) {
    if (target.recording) return words.deleteRecordingDetail
    if (!target.task) return words.deleteTranscriptDetail
    if (target.task.kind === 'summary') return words.deleteSummaryTaskDetail
    if (['failed', 'cancelled'].includes(target.task.diarization_state ?? '')) return words.deleteDiarizationTaskDetail
    return words.deleteTranscriptionTaskDetail
  }

  async function removeSelected() {
    if (!api || !deleteTarget || deleting) return
    const target = deleteTarget
    const id = target.job.id
    deleting = true
    deleteProblem = ''
    try {
      let message = target.task ? words.taskDeleted : words.transcriptDeleted
      let recycleFailed = false
      if (target.recording) {
        const result = await api.call<{ recycleFailed: boolean }>('removeRecording', { id, include_source: deleteSource })
        recycleFailed = result.recycleFailed
        message = recycleFailed ? words.recordingTrashPending : words.recordingDeleted
      } else if (target.task) await api.deleteTask(target.task.id)
      else await api.removeTranscript(id)
      if (!target.task && content?.job.id === id) content = undefined
      if (target.task && selectedJob === id) selectedTaskId = ''
      if (target.recording && draft?.id === id) draft = undefined
      deleteTarget = undefined
      await refresh()
      notice(message, recycleFailed)
    } catch (error) { deleteProblem = String((error as Error).message ?? error) }
    finally { deleting = false }
  }

  function askMerge(job: Job) {
    mergeTarget = job
    mergeOtherId = mergeProblem = ''
    mergeTitle = (job.title + ' · ' + words.mergedTitleSuffix).slice(0, 300)
    mergeReversed = false
  }

  async function mergeSelected() {
    if (!api || !mergeTarget || !mergeOther?.result || merging) return
    merging = true
    mergeProblem = ''
    try {
      const ids = [mergeTarget.id, mergeOther.id]
      const id = await api.call<string>('mergeRecordings', { ids: mergeReversed ? ids.reverse() : ids, title: mergeTitle })
      mergeTarget = undefined
      query = from = to = filterCalendar = ''
      selectedTags = []
      await refresh()
      await showTranscript(id)
      notice(words.mergedRecordings)
    } catch (error) { mergeProblem = String((error as Error).message ?? error) }
    finally { merging = false }
  }
</script>

{#snippet recordButton()}
  <Button tone={recording ? 'record' : 'primary'} disabled={!api || busy} onclick={toggleRecord}>
    {#if recording}<Square fill="currentColor" />{words.stopRecording}<span class="mono">{elapsed}</span>
    {:else}<Circle fill="currentColor" />{words.startRecording}{/if}
  </Button>
  {#if api && (meetingPanel || snapshot.meeting_widget_available)}
    <Button onclick={() => void act(() => api.meetingWidget({ action: 'open' }))}><Captions />{words.meetingPanel}</Button>
  {/if}
{/snippet}

{#snippet callStatus()}
  <CallStatus calls={snapshot.calls} recording={snapshot.recording} {browserRequest} {elapsed} {locale} zone={timeZone} {words} {busy}
    hideRecording={Boolean(meetingPanel)} source={recordingSource}
    start={async (id, event) => { if (api) { await api.call('recordDetected', { id, event }); await refresh() } }} />
{/snippet}

{#snippet meetingBody(meeting: Meeting)}
  {@const key = meeting.account + '/' + meeting.calendar}
  {@const source = eventSource(meeting)}
  {@const sourceCalendar = availableCalendars.get(key)}
  {@const remote = !meeting.calendar_removed && !meeting.local_job_id && snapshot.events.some((item) => item.id === meeting.id)}
  {@const editable = remote && meeting.remote_id && !meeting.series && !(meeting.has_guests ?? meeting.attendees.length > 0)
    && !disconnectedAccounts.has(meeting.account) && sourceCalendar && sourceCalendar.connected !== false
    && (sourceCalendar.writable || sourceCalendar.can_authorize_write)}
  <MeetingDetails {meeting} {locale} {words} {api} zone={eventZone}
    tagColors={snapshot.tag_colors} allTags={tagCatalog} {renameTag}
    setTagColor={async (tag, color) => { await api?.call('setTagColor', { tag, color }); await refresh() }}
    {...source} sourceColor={snapshot.settings.calendar_colors?.[key] ?? meeting.color}
    folder={snapshot.settings.meeting_files_dir} alternate={detailMode === 'side' ? 'dialog' : 'side'}
    close={() => { activeMeeting = undefined }}
    switchView={() => { layout.detailMode = detailMode === 'side' ? 'dialog' : 'side' }}
    importRecording={importMeetingRecording} recordMeeting={recordMeeting}
    copyEvent={remote ? () => { calendarAction = 'copy' } : undefined}
    editEvent={editable ? () => { calendarAction = 'update' } : undefined}
    deleteEvent={editable ? () => { calendarAction = 'delete' } : undefined}
    linkEvent={remote && snapshot.events.some((item) => !item.calendar_removed && item.id !== meeting.id
      && (!meeting.occurrence || item.occurrence !== meeting.occurrence)) ? () => { calendarAction = 'link' } : undefined}
    tags={snapshot.event_tags?.[meeting.id] ?? []}
    recordings={related} summaries={snapshot.summaries} openRecording={openMeetingMaterial}
    transcribe={(job) => void act(() => { activeMeeting = undefined; return showDraft(job.id) })}
    summarize={(job) => { activeMeeting = undefined; summaryTarget = job }}
    saveTags={async (tags) => {
      if (!api) return
      const saved = await api.call<string[]>('setEventTags', { id: meeting.id, tags })
      snapshot.event_tags = { ...snapshot.event_tags, [meeting.id]: saved }
      await refresh()
    }} />
{/snippet}

{#if tray}
  <div class="tray-panel stack">
    <div class="row spread"><strong>{words.appName}</strong><span class:ok={native || snapshot.obs.connected} class="pill">
      {recording ? words.recording : native ? words.nativeSource : snapshot.obs.connected ? words.obsReady : words.obsWaiting}
    </span></div>
    <p class="muted small">{noticeText || (native ? words.readyForRecording : words.trayHint)}</p>
    {@render recordButton()}
    {@render callStatus()}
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
          <Button tone="icon" label={words.connect} onclick={() => go('settings', 'calendars')}><Plus /></Button>
        </div>
        {#each connectedAccounts as account (account.id)}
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
            {#each connectedCalendars.filter((item) => item.account === account.id) as item (item.id)}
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
        {#if !connectedAccounts.length}
          <button class="text-link" type="button" onclick={() => go('settings', 'calendars')}>{words.connect}<ArrowUpRight /></button>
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
            <div class="row arrows">
              <Button tone="icon" label={words.previous} onclick={() => move(-1)}><ChevronLeft /></Button>
              <Button tone="icon" label={words.next} onclick={() => move(1)}><ChevronRight /></Button>
            </div>
            <Button onclick={() => goDate(new Date())}>{words.today}</Button>
          {/if}
          <h1>{section === 'calendar' ? pageTitle || words.calendar : section === 'settings' ? words[settingsSection] : words[section]}</h1>
          {#if section === 'calendar'}
            <select class="calendar-view" aria-label={words.calendarView} bind:value={view}>
              {#each views as mode}<option value={mode.id}>{words[mode.label]}</option>{/each}
            </select>
            {#if api && snapshot.calendars.some((item) => item.writable)}
              <Button onclick={() => { calendarAction = 'create' }}><CalendarPlus />{words.createCalendarEvent}</Button>
            {/if}
          {/if}
        </div>
        <div class="row top-actions">
          {@render recordButton()}
          <WorkspaceActions {words} available={Boolean(api)} importFile={addMedia}
            dictationDisabled={recording} openDictation={() => { if (api) void act(() => api.dictation('open')) }}
            syncing={snapshot.syncing} syncDisabled={!connectedAccounts.length}
            sync={() => { if (api) void act(() => api.call('sync')) }} />
        </div>
      </header>
      {@render callStatus()}
      {#if connectivity || !snapshot.version && api}
        <div class="engine-message" role="status">{connectivity || words.initializing}</div>
      {/if}
      {#if section === 'calendar'}
        {#if api}
          <CalendarSyncStatus {locale} {words} accounts={connectedAccounts} calendars={connectedCalendars}
            accountLabels={snapshot.settings.account_labels} calendarLabels={snapshot.settings.calendar_labels}
            authorizing={snapshot.google_authorizing} syncing={snapshot.syncing} signIn={() => go('settings', 'calendars')}
            retry={() => void act(() => api.call('sync'))} cancelSignIn={() => void act(() => api.call('cancelAuthorize'))} />
        {/if}
        <div class="calendar-frame" class:expanded={presentedMeeting && detailMode === 'side'}>
          <div class="grid-shell">
            <CalendarGrid events={calendarEvents} jobs={snapshot.jobs} sourceLabels={calendarSources}
              {locale} {words} {view} {date} {timeZone} zones={calendarZones} changed={rangeChanged}
              select={(event) => { activeMeeting = event }} />
            {#if !connectedAccounts.length && !localEvents.length}
              <div class="calendar-empty"><CalendarDays /><span>{words.emptyCalendars}</span></div>
            {/if}
          </div>
          {#if presentedMeeting}
            {#key presentedMeeting.id}
              <MeetingPresentation mode={detailMode} title={presentedMeeting.title} {words}
                close={() => { activeMeeting = undefined }}>
                {@render meetingBody(presentedMeeting)}
              </MeetingPresentation>
            {/key}
          {/if}
        </div>
      {:else if section === 'archive' && api}
        <div class="scroll-pane">
          {#if snapshot.settings.processing?.archive}
            <Archive {words} {locale} request={(action, data) => api.call('archive', { action, data })} />
          {:else}
            <div class="detail-empty stack">
              <p>{words.archiveEnable}</p>
              <Button onclick={() => go('settings', 'recordingMode')}>{words.archiveLink}</Button>
            </div>
          {/if}
        </div>
      {:else if section === 'people' && api}
        <div class="scroll-pane">
          <PeopleView {api} {words} {locale} accounts={snapshot.accounts} openRecording={(id) => void act(() => showTranscript(id))} />
        </div>
      {:else if (section === 'prompts' || section === 'aiAgents') && api}
        <div class="scroll-pane">
          {#if section === 'prompts'}<PromptWorkspace {api} {words} />
          {:else}<AgentSettings {api} {words} initialHarness={harnessToConfigure} openPlugins={() => go('settings', 'plugins')} />{/if}
        </div>
      {:else if section === 'settings' && api}
        <div class="scroll-pane">
          {#key settingsSection}<Settings section={settingsSection} {snapshot} {words} {api} {notice} {refresh} {signInAgain}
            openHarness={(id) => { go('aiAgents'); harnessToConfigure = id }} />{/key}
        </div>
      {:else if section === 'models'}
        <div class="scroll-pane"><ModelCatalog {api} {snapshot} {words} {locale} {act} refresh={() => refresh()} /></div>
      {:else if section === 'inbox' || section === 'library'}
        <div class="split">
          <div class="items">
            {#if section === 'library'}
              <div class="filters form">
                <label class="field search"><Search /><input bind:value={query} aria-label={words.searchTitle} placeholder={words.searchTitle} /></label>
                <TagPicker options={recordingTagOptions} value={selectedTags} {words} label={words.filterByTags}
                  colors={snapshot.tag_colors} change={(tags) => { selectedTags = tags }} />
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
            {#each section === 'inbox' ? [...taskEntries, ...pendingRecordings.map((job) => ({ job, task: undefined }))]
              : archive.map((job) => ({ job, task: undefined as Task | undefined })) as entry (entry.task?.id ?? entry.job.id)}
              {@const item = entry.job}
              {@const linked = snapshot.events.find((event) => event.id === item.event_key)}
              {#if section === 'inbox' && pendingRecordings[0]?.id === item.id && !entry.task}
                <h3 class="muted small" style="margin: 12px">{words.untranscribedRecordings}</h3>
              {/if}
              <RecordingRow {item} task={entry.task} {section} {linked} {api} {words} {locale} {act}
                tags={snapshot.recording_tags?.[item.id] ?? []} tagColors={snapshot.tag_colors}
                active={section === 'library' ? content?.job.id === item.id
                  : entry.task ? selectedTask?.id === entry.task.id : selectedJob === item.id && !selectedTask}
                select={() => selectJob(item, entry.task)} showMeeting={showCalendarEvent}
                summarize={() => { summaryTarget = item }} remove={() => askDelete(item, entry.task)}
                transcribe={() => showDraft(item.id)} rename={() => askRename(item)}
                discard={canDiscard(item) ? () => askDelete(item, undefined, true) : undefined}
                merge={section === 'library' && snapshot.jobs.length > 1 ? () => askMerge(item) : undefined}
                editAssociation={section === 'library' ? () => void act(() => showDraft(item.id, '', true)) : undefined}
                exportFiles={section === 'library' ? () => openRecordingExport(item) : undefined}
                editTags={section === 'library' ? () => { tagTarget = item } : undefined} />
            {:else}
              <div class="empty">
                {#if section === 'inbox'}<Inbox />{:else}<Captions />{/if}
                <h2>{section === 'inbox' ? words.noInbox : words.noArchive}</h2>
                <p>{section === 'inbox' ? words.noInboxDetail
                  : selectedTags.length ? words.noRecordingTagMatches : words.noArchiveDetail}</p>
                {#if section === 'library' && selectedTags.length}
                  <Button onclick={() => { selectedTags = [] }}>{words.eraseSelection}</Button>
                {/if}
              </div>
            {/each}
          </div>
          <div class="item-detail">
            {#if section === 'library' && content && api}
              {#key content.job.id}
                <TranscriptView {content} {snapshot} {locale} {words} {api} {notice} {review}
                  showMeeting={showCalendarEvent} {exportRequest} {materialFocus} {renameTag}
                  editTags={() => { tagTarget = content?.job }}
                  editAssociation={() => void act(() => showDraft(content!.job.id, '', true))}
                  summarize={() => { summaryTarget = content!.job }}
                  removeTranscript={() => askDelete(content!.job)} rename={() => askRename(content!.job)}
                  discard={canDiscard(content.job) ? () => askDelete(content!.job, undefined, true) : undefined}
                  merge={snapshot.jobs.length > 1 ? () => askMerge(content!.job) : undefined}
                  openPart={(id) => void act(() => showTranscript(id))}
                  retry={() => void act(() => showDraft(content!.job.id))}
                  settings={(subsection) => go('settings', subsection)} updated={async (id = content?.job.id) => {
                    if (id && content?.job.id === id) {
                      const latest = await api.call<Transcript>('transcript', { id })
                      if (content?.job.id === id) content = latest
                    }
                    await refresh()
                  }} />
              {/key}
            {:else if section === 'inbox' && selected && (selectedTask || !selectedTaskId)}
              <InboxDetails {selected} task={selectedTask} {api} {snapshot} {words} {locale} {act}
                transcribe={() => showDraft(selected.id)} showMeeting={showCalendarEvent}
                remove={() => askDelete(selected, selectedTask)} rename={() => askRename(selected)}
                discard={canDiscard(selected) ? () => askDelete(selected, undefined, true) : undefined}
                summarize={() => { summaryTarget = selected }} />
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

{#if tagTarget && snapshot && api}
  {@const id = tagTarget.id}
  <Modal title={words.editRecordingTags} label={words.close} close={() => { tagTarget = undefined }}>
    <TagPicker options={tagCatalog} value={snapshot.recording_tags?.[id] ?? []} colors={snapshot.tag_colors}
      {words} label={words.editRecordingTags} dismiss={() => { tagTarget = undefined }} rename={renameTag}
      save={async (tags) => { await api.call('setRecordingTags', { id, tags }); await refresh() }} />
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
  {@const label = deleteTarget.recording ? words.deleteRecording : deleteTarget.task ? words.deleteTask : words.deleteTranscript}
  <Modal title={label} label={words.close}
    close={() => { if (!deleting) deleteTarget = undefined }}>
    <div class="stack delete-transcript">
      <strong>{deleteTarget.job.title}</strong>
      {#if deleteTarget.task}<small class="muted">{deleteTarget.task.kind === 'summary' ? words.summaryTask : words.transcriptTask}</small>{/if}
      <p class="muted">{deleteDetail(deleteTarget)}</p>
      {#if deleteTarget.recording && deleteTarget.job.source}
        <label class="row"><input type="checkbox" bind:checked={deleteSource} disabled={deleting} />
          {words.deleteOriginalRecording}</label>
        <small class="muted overflow">{deleteTarget.job.source}</small>
      {/if}
      {#if deleteProblem}<p class="transcript-danger" role="alert">{deleteProblem}</p>{/if}
      <div class="modal-footer">
        <Button disabled={deleting} onclick={() => { deleteTarget = undefined }}>{words.cancel}</Button>
        {#if deleteTarget.task}
          <Button tone="primary" disabled={deleting} onclick={() => void removeSelected()}>{label}</Button>
        {:else}
          <button type="button" class="button transcript-danger" disabled={deleting}
            onclick={() => void removeSelected()}>{label}</button>
        {/if}
      </div>
    </div>
  </Modal>
{/if}

{#if mergeTarget && api}
  <Modal title={words.mergeRecordings} label={words.close}
    close={() => { if (!merging) mergeTarget = undefined }}>
    <form class="stack" onsubmit={(event) => { event.preventDefault(); void mergeSelected() }}>
      <p class="muted">{words.mergeRecordingsDetail}</p>
      <label class="field">{words.mergeSecondPart}
        <select bind:value={mergeOtherId} disabled={merging}>
          <option value="">{words.chooseRecording}</option>
          {#each snapshot.jobs.filter((job) => job.id !== mergeTarget?.id) as part (part.id)}
            <option value={part.id}>{part.title} · {shortDate(part.started, locale)}{part.result ? '' : ' · ' + words.transcribe}</option>
          {/each}
        </select>
      </label>
      {#if mergeOther}
        <div class="row spread">
          <div class="stack">
            <small class="muted">{words.mergeOrder}</small>
            <ol><li>{mergeReversed ? mergeOther.title : mergeTarget.title}</li>
              <li>{mergeReversed ? mergeTarget.title : mergeOther.title}</li></ol>
          </div>
          <Button onclick={() => { mergeReversed = !mergeReversed }} disabled={merging}>{words.swapMergeOrder}</Button>
        </div>
        {#if !mergeOther.result && ['inbox', 'cancelled', 'failed'].includes(mergeOther.state)}
          <Button onclick={() => {
            const id = mergeOther!.id
            mergeTarget = undefined
            void act(() => showDraft(id))
          }}>{words.transcribe}</Button>
        {/if}
      {/if}
      <label class="field">{words.title}<input bind:value={mergeTitle} maxlength="300" disabled={merging} required /></label>
      {#if mergeProblem}<p role="alert" class="transcript-danger">{mergeProblem}</p>{/if}
      <div class="modal-footer">
        <Button onclick={() => { mergeTarget = undefined }} disabled={merging}>{words.cancel}</Button>
        <Button type="submit" tone="primary" disabled={merging || !mergeOther?.result || !mergeTitle.trim()}>{words.mergeRecordings}</Button>
      </div>
    </form>
  </Modal>
{/if}

{#if summaryTarget && api}
  {@const previous = snapshot.summaries?.[summaryTarget.id]}
  <SummaryDialog job={summaryTarget} previous={previous?.status === 'failed' ? previous : undefined}
    {api} {words} close={() => { summaryTarget = undefined }}
    started={() => {
      const id = summaryTarget!.id
      summaryTarget = undefined
      go('inbox')
      selectedJob = id
      selectedTaskId = id + ':summary'
      notice(words.summarySubmitted)
      void refresh()
    }}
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

{#if calendarAction && api}
  <CalendarEventDialog action={calendarAction} meeting={calendarAction === 'create' ? undefined : presentedMeeting}
    calendars={snapshot.calendars} accounts={calendarAccounts} events={snapshot.events}
    plugins={snapshot.calendar_plugins} copies={presentedMeeting ? syncedCopies(presentedMeeting) : []}
    calendarLabels={snapshot.settings.calendar_labels} accountLabels={snapshot.settings.account_labels}
    authorizing={snapshot.google_authorizing} syncing={snapshot.syncing} zone={eventZone} {locale} {api} {words}
    openSettings={() => { calendarAction = undefined; go('settings', 'calendars') }}
    close={() => { calendarAction = undefined }} saved={async (event) => {
      if (calendarAction === 'delete') activeMeeting = undefined
      if (event) showCalendarEvent(event)
      calendarAction = undefined
      await refresh()
    }} />
{/if}

{#if draft && api}
  <RecordingCard job={draft} {api} {locale} {words} models={snapshot.models} accounts={calendarAccounts}
    defaultModel={snapshot.settings.model ?? snapshot.default_model} candidates={matching} associationOnly={draftAssociation}
    match={(url) => { if (api) void act(async () => {
      matching = await api.call('match', { id: draft!.id, url })
    }) }} close={() => { draft = undefined }} accept={(metadata) => {
      if (!api) return
      return act(async () => {
        const id = draft!.id
        const linkedJob = await api.call<Job>('linkMeeting', { id, metadata })
        if (metadata.event_key === 'local') metadata = { ...metadata, event_key: 'local:' + id }
        if (draftAssociation) {
          draft = undefined
          if (content?.job.id === id) content = await api.call<Transcript>('transcript', { id })
          return
        }
        if (!['ready', 'review', 'queued', 'running'].includes(linkedJob.state)) {
          await api.call('queue', { id, metadata })
        }
        draft = undefined
        if (linkedJob.result && ['ready', 'review'].includes(linkedJob.state)) {
          await showTranscript(id)
          return
        }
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
  .calendar-view { padding: 6px 8px; min-height: 33px; }
  .text-link { display: flex; align-items: center; gap: 4px; background: none; color: var(--accent); border: 0; padding: 3px 3px; font-size: 12px; font-weight: 580; }
  .text-link :global(svg) { width: 12px; height: 12px; }
  .text-link:hover { text-decoration: underline; }
  .calendar-frame { margin: 0 17px 15px; flex: 1; min-height: 0; border-radius: 10px; border: 1px solid var(--line); background: var(--surface); overflow: hidden; display: grid; grid-template-columns: minmax(0,1fr); }
  .calendar-frame.expanded { grid-template-columns: minmax(0, 1fr) minmax(260px, 340px); }
  .grid-shell { position: relative; height: 100%; min-width: 0; min-height: 0; }
  .calendar-empty { pointer-events: none; position: absolute; top: 96px; left: 50%; transform: translateX(-50%); display: flex; align-items: center; gap: 7px; max-width: 90%; padding: 8px 11px; background: var(--surface); color: var(--muted); border: 1px solid var(--line); font-size: 12px; border-radius: 7px; }
  .scroll-pane, .split { flex: 1; min-height: 0; margin: 0 17px 15px; border-radius: 10px; border: 1px solid var(--line); background: var(--surface); overflow: auto; }
  .split { display: grid; grid-template-columns: minmax(235px, 300px) minmax(0, 1fr); overflow: hidden; }
  .items { border-right: 1px solid var(--line); overflow: auto; padding: 8px 0; }
  .item-detail { overflow: auto; }
  .detail-empty { min-height: 100%; align-content: center; padding: 40px 24px; }
  .filters { padding: 7px 11px 13px; border-bottom: 1px solid var(--line); }
  .search { position: relative; }
  .search :global(svg) { position: absolute; left: 8px; top: 8px; }
  .search input { padding-left: 29px; }
  .engine-message { margin: 0 17px 8px; color: var(--muted); font-size: 12px; overflow-wrap: anywhere; }
  .notice { position: fixed; z-index: 3; bottom: 19px; right: 19px; max-width: min(420px, 75%); background: var(--surface); border: 1px solid var(--line-strong); border-radius: 9px; padding: 8px 8px 8px 13px; display: flex; align-items: center; gap: 12px; }
  .notice.problem { color: var(--danger); }
  .tray-panel { padding: 13px 15px; background: var(--surface); min-height: 100%; }
  @media(max-width: 960px) {
    .workspace { grid-template-columns: 187px minmax(0, 1fr); }
    .topbar h1 { font-size: 20px; }
    .calendar-frame.expanded { grid-template-columns: minmax(0, 1fr) 255px; }
  }
</style>
