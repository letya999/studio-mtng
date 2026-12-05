<script lang="ts">
  import { tick, untrack } from 'svelte'
  import { CalendarDays, Check, ExternalLink, FolderPlus, Video } from '@lucide/svelte'
  import type { AttendeeContact, Desktop, Destination, Locale, MediaKind, Meeting, Segment, Snapshot, Transcript } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import { dateLabel, meetingTime, time } from '../../shared/dates'
  import Button from '../../shared/ui/Button.svelte'
  import Modal from '../../shared/ui/Modal.svelte'
  import AudioPlayer from '../../shared/ui/AudioPlayer.svelte'
  import RecordingActions from '../../entities/recording/RecordingActions.svelte'
  import type { ExtraAction } from '../../entities/recording/extraAction'
  import { clockText } from '../../shared/duration'
  import MeetingAbout from '../../entities/meeting/MeetingAbout.svelte'
  import { eventLabel, joinLabel, webLink } from '../../entities/meeting/meetingLinks'
  import RecordingTags from '../../entities/recording/RecordingTags.svelte'
  import RecordingTabs, { type RecordingTab } from './RecordingTabs.svelte'
  import LibraryFiles from './LibraryFiles.svelte'
  import TranscriptPane from './TranscriptPane.svelte'
  import SpeakerPicker from './SpeakerPicker.svelte'
  import { speakerChoices, type SpeakerChoice } from './speakerChoices'
  import SummaryCard from '../../entities/summary/SummaryCard.svelte'
  let { content, snapshot, words, locale, api, notice, updated, settings, review, retry, showMeeting, summarize, removeTranscript, rename, extra = [], exportRequest, materialFocus }: {
    content: Transcript; snapshot: Snapshot; words: Words; locale: Locale; api: Desktop
    notice: (text: string, error?: boolean) => void; updated: (id?: string) => Promise<void>
    settings: () => void; review?: number; retry: () => void
    showMeeting: (event: Meeting) => void; summarize: () => void; removeTranscript: () => void
    rename?: () => void; extra?: ExtraAction[]; exportRequest?: { id: string; nonce: number }
    materialFocus?: 'recording' | 'transcript' | 'summary'
  } = $props()
  let editing = $state(false)
  let saving = $state(false)
  let expectedSpeakers = $state<number>()
  let audio = $state<HTMLAudioElement>()
  let playing = $state(false)
  let playerArea = $state<HTMLDivElement>()
  let tab = $state<RecordingTab>('details')
  let visited = $state<RecordingTab[]>(['details'])
  const tabs: RecordingTab[] = ['details', 'transcript', 'summary', 'files']
  const paneId = $props.id()
  let range = $state<{ start: number; end: number }>()
  let activeIndex = $state<number>()
  function selectTab(next: RecordingTab) {
    tab = next
    if (!visited.includes(next)) visited = [...visited, next]
  }
  $effect(() => {
    const focus = materialFocus
    if (!focus) return
    if (focus === 'recording') {
      playerArea?.scrollIntoView({ block: 'nearest' })
      playerArea?.focus({ preventScroll: true })
    } else {
      untrack(() => selectTab(focus))
      void tick().then(() => document.getElementById(paneId + '-panel-' + focus)?.focus({ preventScroll: true }))
    }
  })
  $effect(() => {
    if (!range || !audio) return
    let frame: number
    const check = () => {
      stopAtBoundary()
      if (range) frame = requestAnimationFrame(check)
    }
    frame = requestAnimationFrame(check)
    return () => cancelAnimationFrame(frame)
  })
  let exportOpen = $state(false)
  let destinations = $state<Record<MediaKind, string>>({ video: '', transcript: '', summary: '' })
  let confirmed = $state<Record<MediaKind, boolean>>({ video: false, transcript: false, summary: false })
  const kinds: MediaKind[] = ['video', 'transcript', 'summary']
  let remove = $state(false)
  const job = $derived(content.job)
  $effect(() => {
    if (review) untrack(() => selectTab('transcript'))
  })
  let handledExport = 0
  $effect(() => {
    if (!exportRequest || exportRequest.id !== job.id || exportRequest.nonce === handledExport) return
    handledExport = exportRequest.nonce
    exportOpen = true
  })

  const progress = $derived(Object.values(snapshot.export_progress).filter((item) => item.id === job.id))
  const event = $derived(snapshot.events.find((item) => item.id === job.event_key))
  const people = $derived(snapshot.people ?? [])
  const separating = $derived(job.diarization_state === 'queued' || job.diarization_state === 'running')
  const summaryRunning = $derived(snapshot.summaries?.[job.id]?.status === 'running')
  const savedFolders = $derived([...snapshot.destinations].sort((a, b) =>
    Number(Boolean(event && b.account === event.account)) - Number(Boolean(event && a.account === event.account))))
  const tags = $derived(snapshot.recording_tags?.[job.id] ?? [])
  const allTags = $derived([...new Set(Object.values(snapshot.recording_tags ?? {}).flat())].sort((a, b) => a.localeCompare(b)))
  const calendarKey = $derived(event ? event.account + '/' + event.calendar : '')
  const calendar = $derived(snapshot.calendars.find((item) => item.account + '/' + item.id === calendarKey))
  const zone = $derived(snapshot.settings.calendar_zones?.[calendarKey] ?? calendar?.timeZone ?? snapshot.settings.calendar_zone ?? 'local')
  const meetingLink = $derived(webLink(event?.meeting_url) ?? webLink(job.meeting_url))
  const calendarLink = $derived(webLink(event?.url))
  const description = $derived(event?.description.trim() ? event.description : job.description)
  const attendees = $derived(event?.attendees.length ? event.attendees : job.attendees)
  const contacts = $derived(content.attendee_contacts ?? event?.attendee_contacts ?? job.attendee_contacts ?? [])
  const profileOptions = $derived(speakerChoices(people, []))
  const speakerOptions = $derived([...new Set(content.segments.map((line) => line.speaker_id ?? line.speaker))]
    .map((id) => ({ id, name: job.names[id] || speaker(id) })))

  function download(kind: 'result' | 'summary') {
    void action(() => api.call('downloadRecordingDocument', { id: job.id, kind }))
  }

  async function editLine(id: string, line: Segment, index: number, fields: { text: string } | SpeakerChoice) {
    await api.call('editTranscriptLine', { id, index, start: line.start, end: line.end, ...fields })
    await updated(id)
  }
  async function editGroup(rows: { line: Segment; index: number }[], choice: SpeakerChoice) {
    const id = job.id
    const selection = rows.map(({ line, index }) => ({ index, start: line.start, end: line.end }))
    await api.call('editTranscriptLines', { id, selection, ...choice })
    await updated(id)
  }
  async function linkParticipant(contact: AttendeeContact, choice: SpeakerChoice) {
    const id = job.id
    await api.call('linkParticipant', { id, email: contact.email, ...choice })
    await updated(id)
  }
  function selectDestination(kind: MediaKind, id: string) {
    destinations[kind] = id
    confirmed[kind] = false
    if (kind === 'video') remove = false
  }

  function destinationAccount(item: Destination) {
    return snapshot.accounts.find((entry) => entry.id === item.account)?.email
      ?? (item.type === 'drive' ? words.drive : words.local)
  }

  function needsConfirmation(item?: Destination) {
    return item?.type === 'drive' && !!job.event_key && event?.account !== item.account
  }

  function speaker(label: string) {
    if (label === 'UNKNOWN') return words.unknown
    const match = /^SPEAKER_(\d+)$/.exec(label)
    return match ? words.speaker + ' ' + (Number(match[1]) + 1) : label
  }

  async function action(fn: () => Promise<unknown>) {
    try { await fn() }
    catch (error) { notice(String((error as Error).message ?? error), true) }
  }

  function stopAtBoundary() {
    if (!range || !audio || audio.currentTime < range.end) return
    const end = range.end
    range = undefined
    audio.pause()
    activeIndex = undefined
    audio.currentTime = end
  }

  function playChunk(line: Segment, index: number) {
    if (!audio) return
    const end = Number.isFinite(audio.duration) ? Math.min(line.end, audio.duration) : line.end
    if (end <= line.start) return
    if (range && index === activeIndex) {
      if (audio.paused) void audio.play().catch((error) => notice(error.message, true))
      else audio.pause()
      return
    }
    activeIndex = index
    range = { start: line.start, end }
    audio.currentTime = line.start
    void audio.play().catch((error) => { range = undefined; notice(error.message, true) })
  }

  function openNames() {
    expectedSpeakers = job.speaker_count ?? undefined
    editing = true
  }

  async function separateSpeakers() {
    if (saving) return
    saving = true
    const id = job.id
    const speakerCount = expectedSpeakers ?? null
    try {
      await action(async () => {
        await api.call('rediarize', { id, speaker_count: speakerCount })
        if (job.id !== id) return
        editing = false
        await updated(id)
        notice(words.speakerSeparationQueued)
      })
    } finally {
      saving = false
    }
  }

  function addLocal(kind: MediaKind, save = false) {
    void action(async () => {
      const path = await api.choose('directory')
      if (!path) return
      const destination = await api.call<Destination>('localFolder', { path, kind })
      if (save) {
        exportTo(kind, destination)
        return
      }
      await updated()
      selectDestination(kind, destination.id)
    })
  }

  function exportTo(kind: MediaKind, destination: Destination) {
    void action(async () => {
      await api.call('export', {
        id: job.id, destination: destination.id, remove_video: kind === 'video' && remove,
        allow_cross_account: Boolean(needsConfirmation(destination) && confirmed[kind]),
      })
      notice(words.uploadStarted)
    })
  }
</script>

<article class="transcript">
  <div class="stack recording-header">
    <div class="heading">
      <div class="stack">
        <span class="small muted">{dateLabel(job.started, locale, { day: 'numeric', month: 'long', year: 'numeric' })} · {time(job.started, locale)}
          {#if content.duration ?? job.audio_duration} · <span class="mono">{clockText((content.duration ?? job.audio_duration)!)}</span>{/if}</span>
        <h2>{job.title}</h2>
      </div>
      <RecordingActions {job} {api} {words} act={action} {showMeeting} linked={event}
        summarize={summarize} remove={removeTranscript} transcribe={retry} {rename} {extra} {summaryRunning} />
    </div>
    <RecordingTags {tags} {allTags} colors={snapshot.tag_colors} {words}
      saveTags={async (tags) => { await api.call('setRecordingTags', { id: job.id, tags }); await updated() }}
      renameTag={async (oldTag, newTag) => { await api.call('renameRecordingTag', { old: oldTag, new: newTag }); await updated() }}
      setColor={async (tag, color) => { await api.call('setTagColor', { tag, color }); await updated() }} />
    {#if event || meetingLink}
      <div class="row wrap meeting-links">
        {#if event}<span class="row small"><CalendarDays />{snapshot.settings.calendar_labels?.[calendarKey] || event.calendar_name} ·
          {event.all_day ? words.allDay : meetingTime(event.start, event.end, zone)}</span>{/if}
        {#if calendarLink}<button type="button" class="text-link row small"
          onclick={() => void action(() => api.openLink(calendarLink.href))}>{words[eventLabel(calendarLink)]}<ExternalLink /></button>{/if}
        {#if meetingLink}<Button onclick={() => void action(() => api.openLink(meetingLink.href))}>
          <Video />{words[joinLabel(meetingLink)]}</Button>{/if}
      </div>
    {/if}
  </div>
  {#if content.audio}
    <div tabindex="-1" bind:this={playerArea} aria-label={words.recording}>
      <AudioPlayer bind:player={audio} {words} src={`studio-media://${job.id}/audio`} compact {range}
        onError={() => { range = undefined; playing = false; notice(words.playerError, true) }}
        onTime={() => { playing = !!audio && !audio.paused && !audio.ended; stopAtBoundary() }}
        onSeek={() => { range = undefined; activeIndex = undefined }} />
    </div>
  {/if}
  <RecordingTabs id={paneId} active={tab} select={selectTab} {words} />
  {#each tabs as panel (panel)}
    <div role="tabpanel" tabindex="0" id={paneId + '-panel-' + panel} aria-labelledby={paneId + '-tab-' + panel} hidden={tab !== panel}>
      {#if visited.includes(panel)}
        {#if panel === 'details'}
          {#if description.trim() || attendees.length || contacts.length}
            <MeetingAbout {description} {attendees} {contacts} organizer={event?.organizer} {words} columns>
              {#snippet attendeeAction(contact)}
                {@const linked = people.find((person) => person.emails?.includes(contact.email))}
                <SpeakerPicker {words} label={linked?.name ?? words.linkParticipant}
                  scope={words.linkParticipant} options={profileOptions}
                  description={contact.email + ' · ' + words.anotherCalendar}
                  choose={(choice) => linkParticipant(contact, choice)} />
              {/snippet}
            </MeetingAbout>
          {:else}<p class="muted">{words.noMeetingDetails}</p>{/if}
        {:else if panel === 'transcript'}
          <TranscriptPane segments={content.segments} {words} speakers={speakerOptions} {people} {contacts}
            suggestions={content.speaker_suggestions} canPlay={content.audio}
            editable={!separating && (job.state === 'ready' || job.state === 'review')}
            {activeIndex} {playing} {review} speakerName={(line) => speaker(line.speaker)}
            separationSettings={content.audio || content.source_available ? openNames : undefined}
            play={playChunk} download={() => download('result')}
            saveText={(line, index, text) => editLine(job.id, line, index, { text })}
            assign={(line, index, choice) => editLine(job.id, line, index, choice)} assignGroup={editGroup} />
        {:else if panel === 'summary'}
          <SummaryCard summary={snapshot.summaries?.[job.id]} {words} open={() => void action(() => api.call('openSummary', { id: job.id }))}
            load={(id) => api.call('summaryMarkdown', { id })} openLink={(url) => void action(() => api.openLink(url))}
            create={summarize} copy={(text) => void action(() => navigator.clipboard.writeText(text))} download={() => download('summary')} />
        {:else}
          <LibraryFiles {content} destinations={snapshot.destinations} {words}
            reveal={(kind) => void action(() => api.reveal(job.id, kind))}
            openExport={(destination) => void action(() => api.call('showLocalExport', { id: job.id, destination }))}
            openLink={(url) => void action(() => api.openLink(url))} exportFiles={() => { exportOpen = true }} />
          {#if progress.length}<div class="stack">{@render exportStatus(true)}</div>{/if}
        {/if}
      {/if}
    </div>
  {/each}
</article>

{#snippet exportStatus(onlyProgress = false)}
  {#each onlyProgress ? [] : content.exports as item}
      <div class="row wrap"><span class="pill ok"><Check />{words.uploadDone}</span>
        <small>{item.kind === 'video' ? words.video : item.kind === 'summary' ? words.summaryTask : words.textFile}</small>
        {#if item.url}<Button onclick={() => void action(() => api.openLink(item.url!))}><ExternalLink />Drive</Button>
        {:else}<small class="muted overflow">{item.path}</small>{/if}
      </div>
  {/each}
  {#each progress as item}
    <progress value={item.progress} max="1" aria-label={words.exporting}></progress>
  {/each}
{/snippet}

{#if exportOpen}
  <Modal title={words.exportFiles} label={words.close} close={() => { exportOpen = false }}>
    <div class="stack">
      <div class="form-grid">
        {#each kinds as kind}
          {@const destination = savedFolders.find((item) => item.id === destinations[kind])}
          {#if (kind !== 'video' || content.source_available) && (kind !== 'summary' || snapshot.summaries?.[job.id]?.available)}
          <div class="stack" data-export-kind={kind}>
            <label class="field">{kind === 'video' ? words.video : kind === 'summary' ? words.summaryTask : words.textFile}
              <select value={destinations[kind]} onchange={(change) => selectDestination(kind, change.currentTarget.value)}>
                <option value="">{words.chooseFolder}</option>
                {#each savedFolders.filter((item) => item.kind === kind) as item}
                  <option value={item.id}>{item.label} · {destinationAccount(item)}</option>
                {/each}
              </select>
            </label>
            {#if destination && needsConfirmation(destination)}
              <label class="check"><input type="checkbox" bind:checked={confirmed[kind]} />
                {words.confirmDriveAccount} {destinationAccount(destination)}</label>
            {/if}
            {#if kind === 'video' && destination?.type === 'drive' && content.removable_video}
              <label class="check"><input type="checkbox" bind:checked={remove} />{words.removeVideo}</label>
            {/if}
            <div class="row wrap">
              <Button onclick={() => addLocal(kind, true)}><FolderPlus />{words.moveToFolder}</Button>
              {#if destination}
                <Button tone="primary" disabled={(needsConfirmation(destination) && !confirmed[kind])
                  || progress.some((item) => item.destination === destination.id)}
                  onclick={() => exportTo(kind, destination)}>{destination.type === 'local' ? words.move : words.upload}</Button>
              {/if}
            </div>
          </div>
          {/if}
        {/each}
      </div>
      {@render exportStatus()}
      <div class="modal-footer">
        <Button onclick={settings}>{words.useSettings}</Button>
        <Button onclick={() => { exportOpen = false }}>{words.later}</Button>
      </div>
    </div>
  </Modal>
{/if}

{#if editing}
  <Modal title={words.diarizationOptions} label={words.close} close={() => { editing = false }}>
    <form class="stack" onsubmit={(event) => { event.preventDefault(); void separateSpeakers() }}>
      <label class="field">{words.speakerCount}
        <input type="number" min="1" max="30" placeholder={words.automatic} bind:value={expectedSpeakers} />
      </label>
      <div class="modal-footer">
        <Button onclick={() => { editing = false }}>{words.cancel}</Button>
        <Button type="submit" tone="primary" disabled={saving || separating}>{words.rediarizeWithCount}</Button>
      </div>
    </form>
  </Modal>
{/if}
<style>
  .transcript { padding: 16px 21px; min-width: 0; container-type: inline-size; }
  .recording-header { gap: 11px; margin-bottom: 12px; padding-bottom: 14px; border-bottom: 1px solid var(--line); }
  .recording-header h2 { font-size: 25px; line-height: 1.2; max-width: 55ch; overflow-wrap: anywhere; }
  .heading { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 8px; align-items: start; }
  .heading .stack { gap: 4px; }
  .meeting-links :global(svg) { width: 14px; height: 14px; }
  .meeting-links .row { gap: 5px; }
</style>
