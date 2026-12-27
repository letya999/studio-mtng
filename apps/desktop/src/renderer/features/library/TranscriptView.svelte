<script lang="ts">
  import { tick, untrack } from 'svelte'
  import { CalendarDays, Check, Download, ExternalLink, FolderOpen, FolderPlus, Video } from '@lucide/svelte'
  import type { AttendeeContact, Desktop, Destination, Locale, MediaKind, Meeting, Person, Segment, Snapshot, Transcript } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import { dateLabel, meetingTime, time } from '../../shared/dates'
  import Button from '../../shared/ui/Button.svelte'
  import Modal from '../../shared/ui/Modal.svelte'
  import Markdown from '../../shared/ui/Markdown.svelte'
  import AudioPlayer from '../../shared/ui/AudioPlayer.svelte'
  import RecordingActions from '../../entities/recording/RecordingActions.svelte'
  import { clockText } from '../../shared/duration'
  import MeetingAbout from '../../entities/meeting/MeetingAbout.svelte'
  import { eventLabel, joinLabel, webLink } from '../../entities/meeting/meetingLinks'
  import RecordingTags from '../../entities/recording/RecordingTags.svelte'
  import RecordingTabs, { type RecordingTab } from './RecordingTabs.svelte'
  import LibraryFiles from './LibraryFiles.svelte'
  import DriveFolderPicker from './DriveFolderPicker.svelte'
  import MeetingTimeline from '../../entities/meeting/MeetingTimeline.svelte'
  import TranscriptPane from './TranscriptPane.svelte'
  import SpeakerPicker from './SpeakerPicker.svelte'
  import { speakerChoices, type SpeakerChoice } from './speakerChoices'
  import SummaryCard from '../../entities/summary/SummaryCard.svelte'
  import { transcriptPlainText } from './transcriptText'
  let { content, snapshot, words, locale, api, notice, updated, settings, review, retry, showMeeting,
    summarize, removeTranscript, rename, editAssociation, exportRequest, materialFocus, renameTag, editTags,
    discard, merge, openPart }: {
    content: Transcript; snapshot: Snapshot; words: Words; locale: Locale; api: Desktop
    notice: (text: string, error?: boolean) => void; updated: (id?: string) => Promise<void>
    settings: (section?: 'destinations' | 'googleIntegration') => void; review?: number; retry: () => void
    showMeeting: (event: Meeting) => void; summarize: () => void; removeTranscript: () => void
    discard?: () => void; merge?: () => void; openPart?: (id: string) => void
    rename?: () => void; editAssociation?: () => void; exportRequest?: { id: string; nonce: number }
    renameTag?: (old: string, next: string) => Promise<void>; editTags?: () => void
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
  let sharing = $state(false)
  let shared = $state('')
  let exportOpen = $state(false)
  let targetType = $state<Destination['type']>('local')
  let pickDriveFor = $state<MediaKind>()
  let addedFolders = $state<Record<string, Destination>>({})
  let removal = $state<{ destination: string; path: string }>()
  let removing = $state(false)
  let removalError = $state('')
  let moveKind = $state<MediaKind>()
  let transfer = $state<{ email: string; from: Person; to: Person }>()
  let destinations = $state<Record<MediaKind, string>>({ video: '', transcript: '', summary: '' })
  let confirmed = $state<Record<MediaKind, boolean>>({ video: false, transcript: false, summary: false })
  const kinds: MediaKind[] = ['video', 'transcript', 'summary']
  let remove = $state(false)
  const job = $derived(content.job)
  const localPaths = $derived({
    video: content.source_available ? job.source : undefined,
    transcript: job.transcript_path,
    summary: job.summary_path,
  })
  $effect(() => {
    if (review) untrack(() => selectTab('transcript'))
  })
  let handledExport = 0
  $effect(() => {
    if (!exportRequest || exportRequest.id !== job.id || exportRequest.nonce === handledExport) return
    handledExport = exportRequest.nonce
    openExport()
  })

  const progress = $derived(Object.values(snapshot.export_progress).filter((item) => item.id === job.id))
  const event = $derived(snapshot.events.find((item) => item.id === job.event_key))
  const people = $derived(snapshot.people ?? [])
  const processing = $derived(snapshot.jobs.find((item) => item.id === job.id) ?? job)
  const separating = $derived(processing.diarization_state === 'queued' || processing.diarization_state === 'running')
  const savedFolders = $derived([...snapshot.destinations, ...Object.values(addedFolders)
    .filter((item) => !snapshot.destinations.some((folder) => folder.id === item.id))].sort((a, b) =>
    Number(Boolean(event && b.account === event.account)) - Number(Boolean(event && a.account === event.account))))
  const tags = $derived(snapshot.recording_tags?.[job.id] ?? [])
  const allTags = $derived(snapshot.tag_catalog ?? Object.values(snapshot.recording_tags ?? {}).flat())
  const calendarKey = $derived(event ? event.account + '/' + event.calendar : '')
  const drivePolicy = $derived(snapshot.settings.calendar_drive?.[calendarKey])
  const driveFolder = $derived(snapshot.destinations.find((item) => item.id === drivePolicy?.folder))
  let calendarDriveConfirmed = $state('')
  let calendarUploadBusy = $state(false)
  const calendar = $derived(snapshot.calendars.find((item) => item.account + '/' + item.id === calendarKey))
  const zone = $derived(snapshot.settings.calendar_zones?.[calendarKey] ?? calendar?.timeZone ?? snapshot.settings.calendar_zone ?? 'local')
  const meetingLink = $derived(webLink(event?.meeting_url) ?? webLink(job.meeting_url))
  const calendarLink = $derived(webLink(event?.url))
  const description = $derived(event?.description.trim() ? event.description : job.description)
  const attendees = $derived(event?.attendees.length ? event.attendees : job.attendees)
  const contacts = $derived(content.attendee_contacts ?? event?.attendee_contacts ?? job.attendee_contacts ?? [])
  const profileOptions = $derived(speakerChoices(people, []))
  const speakerOptions = $derived([...new Set(content.segments.filter((line) => line.text.trim())
    .map((line) => line.speaker_id ?? line.speaker))].filter((id) => id !== 'UNKNOWN')
    .map((id) => ({ id, name: job.names[id] || speaker(id) })))

  function download(kind: 'result' | 'summary' | 'agenda') {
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
    const from = people.find((profile) => profile.emails?.includes(contact.email))
    if (from) {
      if ('person_id' in choice && choice.person_id === from.id) return
      const to = 'person_id' in choice && people.find((profile) => profile.id === choice.person_id)
      if (!to) throw new Error(words.editPerson)
      transfer = { email: contact.email, from, to }
      return
    }
    await api.call('linkParticipant', { id, email: contact.email, ...choice })
    await updated(id)
  }
  async function transferAddress() {
    if (!transfer || saving) return
    const { email, from, to } = transfer
    const id = job.id
    saving = true
    try {
      await action(async () => {
        await api.call('linkParticipant', { id, email, person_id: to.id, previous: from.id })
        transfer = undefined
        await updated(id)
      })
    } finally { saving = false }
  }
  function recognize() {
    const id = job.id
    void action(async () => {
      await api.call('recognizeSpeakers', { id })
      await updated(id)
    })
  }
  function copy(withSpeakers: boolean) {
    void action(async () => {
      await navigator.clipboard.writeText(transcriptPlainText(content, words.unknown, words.speaker, withSpeakers))
      notice(words.copied)
    })
  }
  function selectDestination(kind: MediaKind, id: string) {
    destinations[kind] = id
    confirmed[kind] = false
    if (kind === 'video') remove = false
  }

  function closeExport() {
    exportOpen = false
    confirmed = { video: false, transcript: false, summary: false }
    remove = false
  }

  function openExport(type: Destination['type'] = 'local') {
    targetType = type
    shared = ''
    exportOpen = true
  }

  async function chooseDriveFolder(account: string, folder: string) {
    const kind = pickDriveFor
    if (!kind) return
    const destination = await api.call<Destination>('driveFolder', { account, folder, kind })
    addedFolders[destination.id] = destination
    selectDestination(kind, destination.id)
    pickDriveFor = undefined
  }

  async function authorizeDrive(account: string, fullDrive?: boolean) {
    const url = await api.call<string>('authorize', { account, ...(fullDrive ? { full_drive: true } : {}) })
    try { await api.openLink(url) }
    catch (error) { await api.call('cancelAuthorize'); throw error }
    await updated(job.id)
  }

  function closeRemoval() {
    if (removing) return
    removal = undefined
    removalError = ''
  }

  async function removeLocalOriginal() {
    if (!removal || removing) return
    const id = job.id
    removing = true
    removalError = ''
    try {
      await api.call('removeDriveOriginal', { id, destination: removal.destination })
      removal = undefined
      await action(() => updated(id))
    } catch (error) {
      removalError = error instanceof Error ? error.message : String(error)
    } finally {
      removing = false
    }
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
    if (range && index === activeIndex && range.start === line.start && range.end === end) {
      if (audio.paused) void audio.play().catch((error) => notice(error.message, true))
      else audio.pause()
      return
    }
    activeIndex = index
    range = { start: line.start, end }
    audio.currentTime = line.start
    void audio.play().catch((error) => { range = undefined; notice(error.message, true) })
  }

  function jumpToMarker(offset: number) {
    if (!audio) return
    range = undefined
    activeIndex = undefined
    audio.currentTime = Number.isFinite(audio.duration) ? Math.min(offset, audio.duration) : offset
    playerArea?.focus({ preventScroll: true })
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

  function addLocal(kind: MediaKind, moveOriginal = false) {
    void action(async () => {
      const path = await api.choose('directory')
      if (!path) return
      const destination = await api.call<Destination>('localFolder', { path, kind })
      exportTo(kind, destination, moveOriginal)
    })
  }

  function exportTo(kind: MediaKind, destination: Destination, moveOriginal = false) {
    void action(async () => {
      await api.call('export', {
        id: job.id, destination: destination.id,
        remove_video: destination.type === 'drive' && kind === 'video' && remove,
        allow_cross_account: Boolean(needsConfirmation(destination) && confirmed[kind]),
        move_original: moveOriginal,
      })
      notice(words.uploadStarted)
    })
  }

  async function uploadCalendar(folder: Destination) {
    calendarUploadBusy = true
    try {
      await action(async () => {
        await api.call('exportCalendar', { id: job.id, destination: folder.id,
          allow_cross_account: calendarDriveConfirmed === folder.id })
        calendarDriveConfirmed = ''
        await updated(job.id)
        notice(words.uploadStarted)
      })
    } finally { calendarUploadBusy = false }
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
        remove={removeTranscript} transcribe={retry} {rename} {editAssociation} {summarize}
        {editTags} {discard} {merge} exportFiles={() => openExport()} />
    </div>
    <RecordingTags {tags} {allTags} colors={snapshot.tag_colors} {words}
      saveTags={async (tags) => { await api.call('setRecordingTags', { id: job.id, tags }); await updated() }}
      {renameTag}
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
  {#if content.merged_parts?.length}
    <div class="row wrap small">
      <strong>{words.mergedParts}</strong>
      {#each content.merged_parts as part (part.id)}
        {#if openPart && snapshot.jobs.some((recording) => recording.id === part.id && recording.result)}
          <button type="button" class="text-link small" onclick={() => openPart(part.id)}>
            {part.title} · {clockText(part.start)}
          </button>
        {:else}<span class="muted">{part.title} · {clockText(part.start)}</span>{/if}
      {/each}
    </div>
  {/if}
  <RecordingTabs id={paneId} active={tab} select={selectTab} {words} />
  {#each tabs as panel (panel)}
    <div role="tabpanel" tabindex="0" id={paneId + '-panel-' + panel} aria-labelledby={paneId + '-tab-' + panel} hidden={tab !== panel}>
      {#if visited.includes(panel)}
        {#if panel === 'details'}
          {#if content.meeting_panel?.markdown !== undefined}
            <details class="saved-agenda">
              <summary>{words.meetingAgenda}</summary>
              <Markdown text={content.meeting_panel.markdown} openLink={(url) => void action(() => api.openLink(url))} />
              <Button onclick={() => download('agenda')}><Download />{words.downloadAgenda}</Button>
            </details>
          {/if}
          {#if content.meeting_panel}<MeetingTimeline entries={content.meeting_panel.entries} {words}
            seek={content.audio ? jumpToMarker : undefined} />{/if}
          {#if editAssociation}<div class="row association">
            <Button onclick={editAssociation}>{job.event_key ? words.changeCalendarEvent : words.assignCalendarEvent}</Button>
          </div>{/if}
          {#if description.trim() || attendees.length || contacts.length}
            <MeetingAbout {description} {attendees} {contacts} organizer={event?.organizer} {words} columns>
              {#snippet attendeeAction(contact)}
                {@const linked = people.find((person) => person.emails?.includes(contact.email))}
                <SpeakerPicker {words} label={linked?.name ?? words.linkParticipant}
                  scope={words.linkParticipant} options={profileOptions} canCreate={!linked}
                  description={contact.email + ' · ' + words.anotherCalendar}
                  choose={(choice) => linkParticipant(contact, choice)} />
              {/snippet}
            </MeetingAbout>
          {:else}<p class="muted">{words.noMeetingDetails}</p>{/if}
        {:else if panel === 'transcript'}
          {#if separating}
            <p class="small muted" role="status">
              {processing.stage === 'identify' ? words.recognizingSpeakers : words.diarization + ' · ' +
                (processing.diarization_state === 'queued' ? words.queued : Math.round((processing.diarization_progress ?? 0) * 100) + '%')}
            </p>
          {:else if processing.diarization_state === 'failed'}
            <p class="small overflow" role="alert">{words.diarization} · {processing.diarization_error || words.failed}</p>
          {/if}
          <TranscriptPane segments={content.segments} {words} speakers={speakerOptions} {people} {contacts}
            suggestions={content.speaker_suggestions} examples={content.speaker_examples} canPlay={content.audio}
            profiles={content.speaker_profiles} pause={() => audio?.pause()}
            editable={!separating && !content.recognizing && (job.state === 'ready' || job.state === 'review')}
            {activeIndex} {playing} {review} speakerName={(line) => speaker(line.speaker)}
            separationSettings={content.audio || content.source_available ? openNames : undefined}
            recognize={job.diarization_state === 'ready' ? recognize : undefined} recognizing={content.recognizing}
            {copy} play={playChunk} download={localPaths.transcript ? () => download('result') : undefined}
            openDrive={!localPaths.transcript && job.transcript_url
              ? () => void action(() => api.openLink(job.transcript_url!)) : undefined}
            saveText={(line, index, text) => editLine(job.id, line, index, { text })}
            assign={(line, index, choice) => editLine(job.id, line, index, choice)} assignGroup={editGroup} />
        {:else if panel === 'summary'}
          <SummaryCard summary={snapshot.summaries?.[job.id]} driveUrl={job.summary_url} {words}
            open={() => void action(() => api.call('openSummary', { id: job.id }))}
            load={(id) => api.call('summaryMarkdown', { id })} openLink={(url) => void action(() => api.openLink(url))}
            create={summarize} copy={(text) => void action(() => navigator.clipboard.writeText(text))} download={() => download('summary')} />
        {:else}
          <LibraryFiles {content} destinations={snapshot.destinations} accounts={snapshot.accounts} {progress} {words}
            reveal={(kind) => void action(() => api.reveal(job.id, kind))}
            openExport={(destination) => void action(() => api.call('showLocalExport', { id: job.id, destination }))}
            moveOriginal={(kind) => { moveKind = kind }}
            updateDrive={(kind, destination) => { selectDestination(kind, destination); openExport('drive') }}
            openLink={(url) => void action(() => api.openLink(url))} exportFiles={() => openExport()}>
            {#snippet calendarDrive()}
              {#if driveFolder && drivePolicy}
                <div class="stack drive-policy">
                  <strong>{driveFolder.label} · {destinationAccount(driveFolder)}</strong>
                  <small class="muted">{kinds.filter((kind) => drivePolicy?.destinations[kind]).map((kind) =>
                    kind === 'video' ? words.meetingAudio : kind === 'summary' ? words.summaryTask : words.transcript).join(' · ')}</small>
                  {#if needsConfirmation(driveFolder)}
                    <label class="check"><input type="checkbox" checked={calendarDriveConfirmed === driveFolder.id}
                      onchange={(event) => { calendarDriveConfirmed = event.currentTarget.checked ? driveFolder!.id : '' }} />
                      {words.confirmDriveAccount} {destinationAccount(driveFolder)}</label>
                  {/if}
                  <div><Button disabled={calendarUploadBusy || (needsConfirmation(driveFolder) && calendarDriveConfirmed !== driveFolder.id)
                    || progress.some((item) => Object.values(drivePolicy?.destinations ?? {}).includes(item.destination))}
                    onclick={() => { if (driveFolder) void uploadCalendar(driveFolder) }}>{words.calendarDriveUpload}</Button></div>
                </div>
              {/if}
            {/snippet}
          </LibraryFiles>
          {#if progress.some((item) => savedFolders.find((folder) => folder.id === item.destination)?.type === 'local')}
            <div class="stack">{@render exportStatus(true)}</div>
          {/if}
        {/if}
      {/if}
    </div>
  {/each}
</article>

{#snippet exportStatus(onlyProgress = false)}
  {#each onlyProgress ? [] : content.exports.filter((item) => item.url || item.path || item.error) as item}
      {@const original = localPaths[item.kind]}
      {@const inProgress = progress.some((upload) => upload.destination === item.destination)}
      <div class="row wrap">
        {#if !item.error && !item.pending && !inProgress}<span class="pill ok"><Check />{words.uploadDone}</span>{/if}
        <small>{item.kind === 'video' ? words.video : item.kind === 'summary' ? words.summaryTask : words.textFile}</small>
        {#if item.url}<Button onclick={() => void action(() => api.openLink(item.url!))}><ExternalLink />{words.openInDrive}</Button>
        {:else}<small class="muted overflow">{item.path}</small>{/if}
        {#if item.error}<small role="alert">{item.error}</small>{/if}
        {#if item.verified && original && !item.stale && !item.pending && !item.error && !progress.length
            && (item.kind !== 'video' || job.origin !== 'history')}
          <Button onclick={() => { removal = { destination: item.destination, path: original } }}>
            {words.removeDriveOriginal}
          </Button>
        {/if}
      </div>
  {/each}
  {#each progress as item}
    <progress value={item.progress} max="1" aria-label={words.exporting}></progress>
  {/each}
{/snippet}

{#if removal}
  <Modal title={words.confirmDriveRemoval} label={words.close} close={closeRemoval}>
    <div class="stack">
      <p>{words.driveRemovalDetail}</p>
      <p class="muted overflow">{removal.path}</p>
      {#if removing}<p class="muted" role="status">{words.driveVerifying}</p>{/if}
      {#if removalError}<p class="overflow" role="alert">{removalError}</p>{/if}
      <div class="modal-footer">
        <Button disabled={removing} onclick={closeRemoval}>{words.cancel}</Button>
        <Button tone="record" disabled={removing} onclick={removeLocalOriginal}>{words.deleteItem}</Button>
      </div>
    </div>
  </Modal>
{:else if pickDriveFor}
  <Modal title={words.driveFolderList} label={words.close} close={() => { pickDriveFor = undefined }}>
    <DriveFolderPicker accounts={snapshot.accounts}
      preferred={savedFolders.find((row) => row.id === destinations[pickDriveFor!])?.account ?? event?.account}
      {api} {words} select={chooseDriveFolder} authorize={authorizeDrive} authorizing={snapshot.google_authorizing}
      close={() => { pickDriveFor = undefined }} />
  </Modal>
{:else if exportOpen}
  <Modal title={words.exportFiles} label={words.close} close={closeExport}>
    <div class="stack">
      <div class="row wrap" role="radiogroup" aria-label={words.exportDestination}>
        <label class="check"><input type="radio" name={paneId + '-export'} value="local" bind:group={targetType} />{words.exportLocalFolder}</label>
        <label class="check"><input type="radio" name={paneId + '-export'} value="drive" bind:group={targetType} />{words.drive}</label>
      </div>
      {#if snapshot.settings.processing?.username && !snapshot.settings.processing.text_only && content.audio}
        {@const server = snapshot.settings.processing}
        <div class="stack">
          <p class="small muted">{words.archiveExportHint} · {server.username} · {server.url}</p>
          <Button disabled={sharing || shared === job.id} onclick={() => action(async () => {
            const id = job.id
            sharing = true
            try {
              await api.call('exportArchive', { id, url: server.url, username: server.username })
              shared = id
              notice(words.saved)
            } finally { sharing = false }
          })}>{shared === job.id ? words.saved : sharing ? words.archiveWorking : words.archiveExport}</Button>
        </div>
      {/if}
      {#if targetType === 'drive' && !snapshot.accounts.length}
        <div><Button onclick={() => settings('googleIntegration')}>{words.driveConnectAccount}</Button></div>
      {/if}
      <div class="form-grid">
        {#each kinds.filter((kind) => localPaths[kind]) as kind}
          {@const folders = savedFolders.filter((item) => item.kind === kind && item.type === targetType)}
          {@const destination = folders.find((item) => item.id === destinations[kind])}
          {@const label = kind === 'video' ? words.video : kind === 'summary' ? words.summaryTask : words.textFile}
          <div class="stack" data-export-kind={kind}>
            {#if folders.length}
              <label class="field">{label}
                <select value={destination?.id ?? ''} onchange={(change) => selectDestination(kind, change.currentTarget.value)}>
                  <option value="">{words.chooseFolder}</option>
                  {#each folders as item}
                    <option value={item.id}>{item.label} · {destinationAccount(item)}</option>
                  {/each}
                </select>
              </label>
            {:else}
              <strong>{label}</strong>
            {/if}
            {#if destination && needsConfirmation(destination)}
              <label class="check"><input type="checkbox" bind:checked={confirmed[kind]} />
                {words.confirmDriveAccount} {destinationAccount(destination)}</label>
            {/if}
            {#if kind === 'video' && destination?.type === 'drive' && content.removable_video}
              <label class="check"><input type="checkbox" bind:checked={remove} />{words.removeVideo}</label>
            {/if}
            <div class="row wrap">
              {#if targetType === 'local'}
                <Button onclick={() => addLocal(kind)}><FolderPlus />{words.chooseFolder}</Button>
              {:else if snapshot.accounts.length}
                <Button onclick={() => { pickDriveFor = kind }}><FolderOpen />{words.browseDriveFolders}</Button>
              {/if}
              {#if destination}
                <Button tone="primary" disabled={(needsConfirmation(destination) && !confirmed[kind])
                  || progress.some((item) => item.destination === destination.id)}
                  onclick={() => exportTo(kind, destination)}>{destination.type === 'local' ? words.exportCopy : words.upload}</Button>
              {/if}
            </div>
          </div>
        {:else}
          <p class="muted">{words.noFilesToUpload}</p>
        {/each}
      </div>
      {@render exportStatus()}
      <div class="modal-footer">
        <Button onclick={() => settings('destinations')}>{words.useSettings}</Button>
        <Button onclick={closeExport}>{words.later}</Button>
      </div>
    </div>
  </Modal>
{/if}

{#if moveKind}
  <Modal title={words.moveOriginal} label={words.close} close={() => { moveKind = undefined }}>
    <p>{words.moveOriginalDetail}</p>
    <div class="modal-footer">
      <Button onclick={() => { moveKind = undefined }}>{words.cancel}</Button>
      <Button tone="primary" onclick={() => {
        if (moveKind) addLocal(moveKind, true)
        moveKind = undefined
      }}>{words.chooseFolder}</Button>
    </div>
  </Modal>
{/if}

{#if transfer}
  <Modal title={words.transferEmail} label={words.close} close={() => { if (!saving) transfer = undefined }}>
    <div class="stack">
      <p>{transfer.email}</p>
      <p>{transfer.from.name} → {transfer.to.name}</p>
      <div class="modal-footer">
        <Button disabled={saving} onclick={() => { transfer = undefined }}>{words.cancel}</Button>
        <Button tone="primary" disabled={saving} onclick={() => void transferAddress()}>{words.transferEmail}</Button>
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
  .drive-policy { padding-block: 10px; border-bottom: 1px solid var(--line); }
  .transcript { padding: 16px 21px; min-width: 0; container-type: inline-size; }
  .recording-header { gap: 11px; margin-bottom: 12px; padding-bottom: 14px; border-bottom: 1px solid var(--line); }
  .recording-header h2 { font-size: 25px; line-height: 1.2; max-width: 55ch; overflow-wrap: anywhere; }
  .heading { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 8px; align-items: start; }
  .heading .stack { gap: 4px; }
  .meeting-links :global(svg) { width: 14px; height: 14px; }
  .meeting-links .row { gap: 5px; }
  .association { margin-bottom: 10px; }
  .saved-agenda { margin-bottom: 10px; }
  .saved-agenda summary { cursor: pointer; padding-block: 6px; font-weight: 630; }
  .saved-agenda :global(.markdown) { padding-block: 6px 10px; }
</style>
