<script lang="ts">
  import { getContext, setContext, onMount, type Snippet, untrack } from 'svelte'
  import { ArrowLeft, Captions, Mic, Trash2 } from '@lucide/svelte'
  import type { Job, Locale, Meeting, Preferences as Settings, TagColor, Theme } from '../shared/contracts'
  import type { Words } from '../shared/i18n'
  import { dayKey, zoneOption } from './shared/dates'
  import { BrowserJournal } from './shared/browserJournal.svelte'
  import { observeControls } from './shared/interactions'
  import { audioOutput } from './shared/audioOutput'
  import { applyTheme } from './shared/theme'
  import { stages } from './features/recording/jobLabels'
  import CalendarSyncStatus from './features/calendar/CalendarSyncStatus.svelte'
  import CalendarFrame from './features/calendar/CalendarFrame.svelte'
  import RecordingList from './features/recording/RecordingList.svelte'
  import RecordingRow from './features/recording/RecordingRow.svelte'
  import InboxDetails from './features/recording/InboxDetails.svelte'
  import { distinctTags, tagKey } from './entities/recording/tagSelection'
  import AudioPlayer from './shared/ui/AudioPlayer.svelte'
  import Button from './shared/ui/Button.svelte'
  import MergeDialog from './features/library/MergeDialog.svelte'
  import MeetingDetails from './features/calendar/MeetingDetails.svelte'
  import CalendarEventDialog from './features/calendar/CalendarEventDialog.svelte'
  import Modal from './shared/ui/Modal.svelte'
  import PcmProbe from './features/settings/PcmProbe.svelte'
  import WorkspaceActions from './WorkspaceActions.svelte'
  import type { SettingsSection } from './features/settings/sections'
  import { calendarData, gridZones, loadCalendarLayout } from './features/calendar/layout'
  import { localCalendarKey } from './features/calendar/localMeetings'
  import { archiveJob, archiveSnapshot, failure, installed, preferences, workspaceApi,
    type Document, type DocumentAction, type Listing, type Request, type Row, type Preferences } from './features/archive/client'
  import ArchiveDocument from './ArchiveDocument.svelte'
  import Workspace from './Workspace.svelte'

  type Section = 'calendar' | 'inbox' | 'library' | 'archive' | 'people' | 'models' | 'prompts' | 'aiAgents' | 'settings'
  let { request, words, locale = $bindable(), web = false, leave, actions, panel, sources, processing, captureLocked = false, start, importFile, exit, locked = false, prefs = $bindable(preferences()) }: {
    prefs?: Preferences; request: Request; words: Words; locale: Locale; web?: boolean; leave?: () => void
    actions?: Snippet; panel?: Snippet<[Listing | undefined, Meeting[]]>; sources?: Snippet; importFile?: () => void; exit?: Snippet
    processing?: Snippet<[Listing | undefined]>; captureLocked?: boolean
    start?: (meeting: Meeting, record: boolean) => void; locked?: boolean
  } = $props()
  if (untrack(() => web)) setContext(audioOutput, () => prefs.output ?? '')
  const journal = getContext<BrowserJournal | undefined>(BrowserJournal)
  $effect(() => journal && observeControls(words, () => section === 'settings' ? section + '.' + settingsSection : section,
    (event, control) => journal.write(event, { control }, false, 'ui')))
  const layoutKey = 'studio.server.calendar-layout'
  let layout = $state(loadCalendarLayout(layoutKey))
  let settingsSection = $state<SettingsSection>('appearance')
  let settingsReturn = $state<Exclude<Section, 'settings'>>('calendar')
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
  let mergeTarget = $state<Job>()
  let summary = $state(false)
  let intent = $state<DocumentAction>()
  let query = $state('')
  let from = $state('')
  let to = $state('')
  let filter = $state('')
  let selectedTags = $state<string[]>([])
  let queueId = $state('')
  let trash = $state(false)
  let remoteEvents = $state<Meeting[]>([])
  let lastRange = ''
  let range = $state<{ start: string; end: string }>()
  let error = $state('')
  let eventError = $state('')
  let busy = $state(false)
  let dictation = $state(false)
  let editing = $state(false)
  let sequence = 0
  const events = $derived([...(list?.events ?? []), ...(list?.profile?.events ?? []), ...remoteEvents])
  const detailMode = $derived(layout.detailMode ?? 'dialog')
  const snapshot = $derived(archiveSnapshot(list, prefs, { locale, theme, calendar_zone: zone }, events))
  const api = $derived(workspaceApi(request, words, prefs, saveSettings, list?.services?.provider))
  const zones = $derived(gridZones(snapshot))
  const google = $derived(list?.services?.calendar && !prefs.paused?.web && !prefs.paused?.['web/web'])
  const active = $derived(list?.meetings.filter(row => !['ready', 'trash'].includes(row.state)).length ?? 0)
  const recordings = $derived(list?.meetings.filter(row => row.state !== 'trash') ?? [])
  const mergeable = $derived(recordings.filter(row => row.state === 'ready' && row.audio))
  const tags = $derived(distinctTags(recordings.flatMap(row => row.tags ?? [])))
  const tagCatalog = $derived(distinctTags([...tags, ...Object.values(snapshot.event_tags ?? {}).flat()]))
  async function changeTags(action: string, fields: Record<string, unknown>) {
    await api.call(action, { ...fields, version: list?.tagState?.version })
    await refresh()
  }
  async function renameTag(old: string, next: string) {
    await changeTags('renameRecordingTag', { old, new: next })
    selectedTags = distinctTags(selectedTags.map(tag => tagKey(tag) === tagKey(old) ? next : tag))
  }
  const setTagColor = (tag: string, color: TagColor) => changeTags('setTagColor', { tag, color })
  const external = $derived(!!list?.profile?.calendar_accounts?.some(item => item.calendar_connected !== false && item.calendar_plugin_available))
  const writable = (event: Meeting) => snapshot.calendars.some(item => item.account === event.account &&
    item.id === event.calendar && item.connected !== false && item.writable)
  const { calendarEvents: schedule, calendarSources, eventSource } = $derived(calendarData(snapshot, layout, words.archive))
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
  const entries = $derived(trash
    ? (list?.meetings ?? []).filter(row => row.state === 'trash').map(row => ({ job: archiveJob(row) }))
    : snapshot.jobs.filter(job => (job.state === 'ready') === (section === 'library')).map(job => ({ job })))
  const queued = $derived(recordings.find(row => row.id === queueId && row.state !== 'ready'))
  const editLocked = $derived(editing || busy || locked)
  $effect(() => { localStorage.setItem(layoutKey, JSON.stringify(layout)) })
  $effect(() => { localStorage.setItem('studio.server.view', view); localStorage.setItem('studio.server.zone', zone) })
  $effect(() => { if (web) { localStorage.setItem('studio.server.theme', theme); applyTheme(theme) } })
  $effect(() => { localStorage.setItem('studio.server.preferences', JSON.stringify(prefs)) })
  $effect(() => {
    if (!google) { lastRange = ''; remoteEvents = []; eventError = ''; return }
    if (range) void loadGoogle(range.start, range.end)
  })
  $effect(() => {
    if (external && range) void request('sync', range).catch(() => { eventError = words.calendarSyncError })
  })
  function saveSettings(values: Settings) {
    const { model, locale: language, calendar_zone, theme: appearance, audio_input, audio_output,
      dictation_model, dictation_language, dictation_languages,
      dictation_dictionary, dictation_hold, dictation_hotkey, dictation_signal, dictation_widget, dictation_copy, ...calendar } = values
    if (audio_input !== undefined) prefs.input = audio_input
    if (audio_output !== undefined) prefs.output = audio_output
    if (dictation_model !== undefined) prefs.dictation_model = dictation_model
    if (dictation_language !== undefined) prefs.dictation_language = dictation_language
    if (dictation_languages !== undefined) prefs.dictation_languages = dictation_languages
    if (dictation_dictionary !== undefined) prefs.dictionary = dictation_dictionary
    if (dictation_hold !== undefined) prefs.hold = dictation_hold
    if (dictation_hotkey !== undefined) prefs.shortcut = dictation_hotkey
    if (dictation_signal !== undefined) prefs.signal = dictation_signal
    if (dictation_widget !== undefined) prefs.widget = dictation_widget
    if (dictation_copy !== undefined) prefs.autoCopy = dictation_copy
    if (model) prefs.model = model
    if (language && web) locale = language
    if (appearance && web) theme = appearance
    if (calendar_zone) zone = calendar_zone
    prefs.calendar = { ...prefs.calendar, ...calendar }
    error = ''
  }
  function notice(message: string) { error = message }
  async function act(task: () => Promise<unknown>) {
    try { await task() } catch (reason) { notice(String((reason as Error).message ?? reason)) }
  }
  function toggle() {
    sidebarClosed = !sidebarClosed
    if (!small.matches) localStorage.setItem('studio.server.sidebar', sidebarClosed ? 'closed' : 'open')
  }
  function go(next: Section, subsection?: SettingsSection) {
    if (next === 'settings') {
      if (section !== 'settings') settingsReturn = section
      if (subsection) settingsSection = subsection
    }
    if (section !== next) query = ''
    if (small.matches) sidebarClosed = section !== 'settings' && next !== 'settings'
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
      if (lastRange === key) { remoteEvents = reply.events.map(item => ({ ...item, calendar: 'web' })); eventError = '' }
    } catch { if (lastRange === key) eventError = words.calendarSyncError }
  }
  export async function refresh(manual = false) {
    const serial = ++sequence
    try {
      if (manual && external && range) await request('sync', range)
      const data = await request<Listing>('list', {})
      if (serial !== sequence) return
      list = data
      if (manual) {
        error = ''
        if (range && google) { lastRange = ''; await loadGoogle(range.start, range.end) }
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
    const poll = setInterval(() => {
      if (!document.hidden && !busy && (section !== 'calendar' || active || prefs.calendar?.calendar_poll !== false)) {
        void refresh()
      }
    }, 5000)
    const sync = setInterval(() => {
      if (document.hidden || !range || prefs.calendar?.calendar_poll === false) return
      if (external) void request('pollCalendar', {}).catch(() => { eventError = words.calendarSyncError })
      if (google) {
        lastRange = ''
        void loadGoogle(range.start, range.end)
      }
    }, 30_000)
    return () => { clearInterval(poll); clearInterval(sync); small.removeEventListener('change', resize) }
  })
  async function open(id: string, showSummary = false, target?: DocumentAction) {
    const row = recordings.find(r => r.id === id)
    if (!row || editing || busy) return
    if (row.state !== 'ready') { go('inbox'); queueId = row.id; return }
    busy = true
    error = ''
    try {
      const doc = await request<Document>('get', { id })
      if (section !== 'library') go('library')
      intent = target
      summary = showSummary || target === 'summary'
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

{#snippet processingSettings()}
  {@render processing?.(list)}
{/snippet}

<Workspace {words} {locale} {date} {goDate} {go} {active} {toggle} {sidebarClosed} {section} {pageTitle}
  {api} {snapshot} {notice} {act} {refresh} {sources} processing={processing ? processingSettings : undefined} openRecording={open}
  bind:layout bind:settingsSection {settingsReturn} localLabel={recordings.length ? words.archive : ''}
  server={{ web, captureLocked: captureLocked || dictation, openTrash: () => { go('library'); trash = true; sidebarClosed = small.matches || sidebarClosed },
    models: installed(list), count: recordings.length, free: list?.free ?? 0, folder: list?.services?.folder }}
  bind:view locked={editLocked} createEvent={() => { selectedEvent = undefined; eventAction = 'create' }}>
  {#snippet footer()}
    <div class="footer stack">
      {#if leave}<Button disabled={editLocked} onclick={leave}><ArrowLeft />{words.archiveBackLocal}</Button>{/if}
      {#if list}<span class="small muted">{(list.free / 1024 ** 3).toFixed(1)} {words.archiveFree}</span>{/if}
    </div>
  {/snippet}
  {#snippet tools()}
    {@render actions?.()}
    {#if web && prefs.widget}
      <Button tone="icon" label={words.openDictation} disabled={captureLocked || editLocked || dictation}
        onclick={() => { dictation = true }}><Mic /></Button>
    {/if}
    <WorkspaceActions {words} {importFile} openDictation={web ? () => { dictation = true } : undefined}
      dictationDisabled={captureLocked || editLocked || dictation} exit={editing ? undefined : exit} sync={() => void refresh(true)} />
  {/snippet}
  {@render panel?.(list, events)}
  {#if error || eventError}<p class="status" role="alert">{error || eventError}</p>{/if}
  {#if Object.values(list?.issues ?? {}).includes('pending')}<p class="status" role="status">{words.archivePending}</p>{/if}
  {#if section === 'calendar'}
    {#if list}
      {#if web}
        <CalendarSyncStatus accounts={(snapshot.calendar_accounts ?? []).filter(a => a.calendar_connected !== false)}
          calendars={snapshot.calendars.filter(c => c.connected !== false)} {locale} {words}
          accountLabels={snapshot.settings.account_labels} calendarLabels={snapshot.settings.calendar_labels}
          authorizing={snapshot.google_authorizing}
          retry={() => void refresh(true)} signIn={() => go('settings', 'calendars')}
          cancelSignIn={() => void act(async () => { await api.call('cancelAuthorize'); await refresh() })} />
      {/if}
      <CalendarFrame {initialScroll} {locale} {words} {view} {date} timeZone={zone} {zones}
        events={schedule} sourceLabels={calendarSources} jobs={snapshot.jobs} {changed} empty={!schedule.length ? words.archiveEmpty : undefined}
        meeting={eventAction ? undefined : selectedEvent} mode={detailMode} close={() => { selectedEvent = undefined }}
        select={event => { if (event.local_job_id) void open(event.local_job_id); else selectedEvent = event }}>
        {#snippet meetingBody(event)}
          {@const key = event.account + '/' + event.calendar}
          <MeetingDetails meeting={event} {locale} {words} openLink={api.openLink} zone={zones[key] ?? zone}
            {...eventSource(event)}
            sourceColor={snapshot.settings.calendar_colors?.[key] ?? event.color}
            alternate={detailMode === 'side' ? 'dialog' : 'side'}
            switchView={() => { layout.detailMode = detailMode === 'side' ? 'dialog' : 'side' }}
            close={() => { selectedEvent = undefined }} tags={snapshot.event_tags?.[event.id] ?? []}
            allTags={tagCatalog} tagColors={snapshot.tag_colors} {renameTag} {setTagColor}
            saveTags={list?.tagState ? tags => changeTags('setEventTags', { id: event.id, tags }) : undefined}
            recordMeeting={start ? async () => { start?.(event, true); selectedEvent = undefined } : undefined}
            upload={start ? () => { start?.(event, false); selectedEvent = undefined } : undefined}
            copyEvent={() => { eventAction = 'copy' }}
            editEvent={writable(event) ? () => { eventAction = 'update' } : undefined}
            deleteEvent={writable(event) ? () => { eventAction = 'delete' } : undefined}
            recordings={snapshot.jobs.filter(job => job.event_key === event.id)} summaries={snapshot.summaries}
            openRecording={(job, destination) => void open(job.id, destination === 'summary')} />
        {/snippet}
      </CalendarFrame>
    {/if}
  {:else if section === 'library' || section === 'inbox'}
    <RecordingList {section} {entries} {snapshot} {locale} {words} options={tags} localLabel={words.archive}
      {localCalendarKey} {zone} bind:query bind:from bind:to bind:filterCalendar={filter} bind:selectedTags
      mobile detail={!!current || !!queued}>
      {#snippet extras()}
        <button class="text-link row" disabled={editLocked} onclick={() => { current = undefined; trash = !trash }}>
          {#if trash}<ArrowLeft />{words.archiveAll}{:else}<Trash2 />{words.archiveTrash}{/if}
        </button>
      {/snippet}
      {#snippet row(item, _task, section)}
        {#if trash}
          {@const row = list?.meetings.find(row => row.id === item.id)}
          {#if row}
            <div class="stack restore"><strong>{row.title}</strong>
              <Button disabled={busy} onclick={() => action(row, 'restore')}>{words.archiveRestore}</Button>
            </div>
          {/if}
        {:else}
          {@const entry = recordings.find(row => row.id === item.id)}
          {@const ready = section === 'library'}
          <RecordingRow {item} {section} linked={events.find(event => event.id === item.event_key)}
            showMeeting={!editLocked && entry ? event => { go('calendar'); selectedEvent = event } : undefined}
            rename={ready ? () => open(item.id, false, 'rename') : undefined}
            editAssociation={ready ? () => open(item.id, false, 'event') : undefined}
            editTags={ready ? () => open(item.id, false, 'tags') : undefined}
            exportFiles={ready ? () => open(item.id, false, 'export') : undefined}
            summarize={ready ? () => open(item.id, true, 'summary') : undefined}
            merge={ready && entry?.audio && mergeable.length > 1 ? () => { mergeTarget = item } : undefined}
            discard={ready ? () => open(item.id, false, 'trash') : undefined}
            cancelJob={entry && ['queued', 'running'].includes(entry.state) ? () => action(entry, 'cancel') : undefined}
            transcribe={entry && ['cancelled', 'failed'].includes(entry.state) ? () => action(entry, 'retry') : undefined} {words} {locale} {act} disabled={editLocked}
            tags={snapshot.recording_tags?.[item.id]} tagColors={snapshot.tag_colors} active={item.id === (current?.id ?? queueId)}
            issue={list?.issues?.[item.id] === 'conflict' ? words.archiveNamed : undefined}
            select={() => open(item.id)} />
        {/if}
      {/snippet}
        {#if list && current}
          {#key current}
            <ArchiveDocument initial={current} {intent} {api} configure={() => go('aiAgents')} {summary} tags={tagCatalog}
              renameTag={list.tagState ? renameTag : undefined} setTagColor={list.tagState ? setTagColor : undefined}
              colors={snapshot.tag_colors} {request} {list} {locale} {words} {web} {events}
              lock={value => { editing = value }} {refresh} back={() => { current = undefined }} queued={() => go('inbox')} />
          {/key}
        {:else if queued}
          {@const job = queued}
          <div class="row queue-actions">
            <Button onclick={() => { queueId = '' }}><ArrowLeft />{words.archiveBack}</Button>
            {#if job.state === 'running' || job.state === 'queued'}
              <Button disabled={busy} onclick={() => action(job, 'cancel')}>{words.cancelTask}</Button>
            {:else}
              <Button disabled={busy} onclick={() => action(job, 'retry')}>{words.retry}</Button>
              <Button disabled={busy} onclick={() => action(job, 'trash')}>{words.archiveTrash}</Button>
            {/if}
          </div>
          <InboxDetails selected={archiveJob(job)} {snapshot} {locale} {words} {act} openLink={api.openLink}
            showMeeting={event => { go('calendar'); selectedEvent = event }} />
          <p class="queue-model">{job.model}
            {#if job.failedStage && stages[job.failedStage]} · {words[stages[job.failedStage]]}{/if}
            {#if job.state === 'failed'} · {words.archiveNoSpeech}{/if}
          </p>
          {#if web && (job.state === 'failed' || job.state === 'cancelled') && (job.audio || job.original)}
            <AudioPlayer {words} src={'/media/' + job.id + '/' + (job.audio ? 'audio' : 'original')}
              onError={() => notice(words.playerError)} />
          {/if}
        {:else}
          <div class="empty center"><Captions /><h2>{trash ? words.archiveTrash : words.chooseRecording}</h2>
            <p>{trash ? words.archiveTrashHint : words.chooseRecordingDetail}</p>
          </div>
        {/if}
    </RecordingList>
  {/if}
</Workspace>

{#if mergeTarget}
  <MergeDialog {mergeTarget} jobs={mergeable.map(archiveJob)} {words} {locale} close={() => { mergeTarget = undefined }}
    submit={async (ids, title) => {
      const revisions = ids.map(id => mergeable.find(item => item.id === id)?.revision)
      const result = await api.call<{ id: string }>('mergeRecordings', { ids, title, revisions })
      query = from = to = filter = ''
      selectedTags = []
      await refresh()
      await open(result.id)
    }} />
{/if}
{#if dictation}
  <Modal title={words.dictation} label={words.close} close={() => { dictation = false }}>
    <PcmProbe quick {api} {words} input={prefs.input} output={prefs.output}
      signal={prefs.signal} autoCopy={prefs.autoCopy} dictionary={prefs.dictionary} />
  </Modal>
{/if}
{#if eventAction}
  <CalendarEventDialog action={eventAction} meeting={selectedEvent} calendars={snapshot.calendars} accounts={snapshot.calendar_accounts ?? []} plugins={snapshot.calendar_plugins} {events} {words} {api} {locale}
    close={() => { eventAction = undefined }} saved={async event => {
      eventAction = undefined
      selectedEvent = event
      await refresh()
    }} />
{/if}

<style>
  .footer { margin-top: auto; }
  .queue-actions, .queue-model { padding: 16px 20px 0; flex-wrap: wrap; }
  .center { height: 100%; align-content: center; }
  .status { padding: 4px 17px 12px; }
  .restore { padding: 10px; }
  [role=alert] { color: var(--danger); }
</style>
