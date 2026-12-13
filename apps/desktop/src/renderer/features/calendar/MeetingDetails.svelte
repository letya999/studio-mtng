<script lang="ts">
  import { onMount } from 'svelte'
  import { ArrowUpRight, Captions, Circle, FileText, FolderOpen, Link2, PanelRight, SquareArrowOutUpRight, Video, X } from '@lucide/svelte'
  import type { Desktop, Job, Locale, Meeting, MeetingFile, MeetingSummary, SuggestedMeetingFile, TagColor } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import { meetingTime, shortDate } from '../../shared/dates'
  import ActionMenu from '../../shared/ui/ActionMenu.svelte'
  import Button from '../../shared/ui/Button.svelte'
  import MeetingAbout from '../../entities/meeting/MeetingAbout.svelte'
  import RecordingTags from '../../entities/recording/RecordingTags.svelte'
  import MeetingMaterials from './MeetingMaterials.svelte'
  import { eventLabel, joinLabel, webLink } from '../../entities/meeting/meetingLinks'

  let { meeting, calendar, account, zone, locale, words, api, folder, alternate, switchView, close,
    importRecording, recordMeeting, tags, saveTags, tagColors = {}, allTags = [], renameTag, setTagColor,
    recordings = [], summaries = {},
    openRecording, transcribe, summarize, copyEvent, editEvent, deleteEvent, linkEvent }: {
    meeting: Meeting; calendar: string; account?: string; zone: string; locale: Locale; words: Words
    api?: Pick<Desktop, 'call' | 'choose' | 'openLink' | 'openMeetingFile'>
    folder?: string; alternate: 'dialog' | 'side'; switchView: () => void; close: () => void
    importRecording: (path: string) => Promise<void>; recordMeeting?: (meeting: Meeting) => Promise<void>
    tags: string[]; saveTags: (tags: string[]) => Promise<void>; tagColors?: Record<string, TagColor>; recordings?: Job[]
    allTags?: string[]; renameTag?: (old: string, next: string) => Promise<void>
    setTagColor?: (tag: string, color: TagColor) => Promise<void>
    summaries?: Record<string, MeetingSummary>
    openRecording?: (job: Job, destination: 'library' | 'recording' | 'transcript' | 'summary') => void
    transcribe?: (job: Job) => void; summarize?: (job: Job) => void
    copyEvent?: () => void; editEvent?: () => void; deleteEvent?: () => void; linkEvent?: () => void
  } = $props()

  const id = $props.id()
  let attached = $state<MeetingFile | null>(null)
  let suggestions = $state<SuggestedMeetingFile[]>()
  let sourceFolder = $state('')
  let busy = $state(false)
  let error = $state('')
  let notice = $state('')
  let editing = $state<'link'>()
  let link = $state('')
  const folderToScan = $derived(sourceFolder || folder)
  const conference = $derived(webLink(meeting.meeting_url))
  const event = $derived(webLink(meeting.url))
  const eventAction = $derived(event ? eventLabel(event) : undefined)
  const showAbout = $derived(Boolean(meeting.description.trim() || meeting.attendees.some((name) => name.trim())))
  const start = $derived(meeting.all_day && meeting.start_date
    ? shortDate(meeting.start_date + 'T12:00:00', locale) : shortDate(meeting.start, locale, zone))
  const end = $derived(meeting.all_day && meeting.end_date
    ? shortDate(new Date(new Date(meeting.end_date + 'T12:00:00').getTime() - 86_400_000), locale)
    : shortDate(meeting.end, locale, zone))

  async function perform(task: () => Promise<unknown>) {
    if (busy) return
    busy = true
    error = ''
    try { await task() }
    catch (cause) { error = (cause as Error).message }
    finally { busy = false }
  }

  onMount(() => {
    if (api) void perform(async () => {
      attached = await api.call<MeetingFile | null>('meetingFile', { id: meeting.id })
      if (folderToScan && !attached && !recordings.some((job) => job.result)) await findFiles()
    })
  })

  async function findFiles() {
    if (api) suggestions = await api.call<SuggestedMeetingFile[]>('suggestMeetingFiles', { id: meeting.id })
  }

  async function attach(values: { path?: string; url?: string }) {
    if (!api) return
    await api.call('attachMeetingFile', { id: meeting.id, ...values })
    attached = await api.call<MeetingFile | null>('meetingFile', { id: meeting.id })
    editing = undefined
  }

  function open(url: URL) {
    if (!api) return
    error = ''
    void api.openLink(url.href).catch((reason: Error) => { error = reason.message })
  }
</script>

<div class="meeting-info">
  <header class="meeting-header">
    <div>
      <h2>{meeting.title || words.noMeeting}</h2>
      <p class="meta">
        <span>{start}{#if end !== start} – {end}{/if} · {meeting.all_day ? words.allDay : meetingTime(meeting.start, meeting.end, zone)}</span>
        {#if calendar || account || eventAction === 'openOutlookEvent'}
          <span title={account}>{calendar || account}{#if eventAction === 'openOutlookEvent' && (calendar || account) !== 'Outlook'}{calendar || account ? ' · ' : ''}Outlook{/if}</span>
        {/if}
      </p>
    </div>
    <div class="meeting-controls">
      <Button onclick={switchView}>
        {#if alternate === 'side'}<PanelRight />{words.meetingInPanel}
        {:else}<SquareArrowOutUpRight />{words.meetingInDialog}{/if}
      </Button>
      {#if api && (event && event.href !== conference?.href || conference || attached || copyEvent || editEvent || linkEvent)}
        <ActionMenu id={'event-menu-' + id} label={words.meetingActions} log="calendar.meeting-actions">
          {#if event && eventAction && event.href !== conference?.href}
            <button type="button" role="menuitem" tabindex="-1" onclick={() => open(event)}>
              <ArrowUpRight />{words[eventAction]}
            </button>
          {/if}
          {#if conference}
            <button type="button" role="menuitem" tabindex="-1" onclick={() => void perform(async () => {
              await navigator.clipboard.writeText(conference.href)
              notice = words.meetingLinkCopied
            })}><Link2 />{words.copyMeetingLink}</button>
          {/if}
          {#if attached}
            <button type="button" role="menuitem" tabindex="-1" disabled={busy}
              onclick={() => void perform(() => attach({}))}><X />{words.removeTranscriptAttachment}</button>
          {/if}
          {#if copyEvent}<button type="button" role="menuitem" tabindex="-1" onclick={copyEvent}>{words.copyCalendarEvent}</button>{/if}
          {#if editEvent}<button type="button" role="menuitem" tabindex="-1" onclick={editEvent}>{words.editCalendarEvent}</button>{/if}
          {#if linkEvent}<button type="button" role="menuitem" tabindex="-1" onclick={linkEvent}>{words.linkCalendarEvents}</button>{/if}
          {#if deleteEvent}<button type="button" role="menuitem" tabindex="-1" onclick={deleteEvent}>{words.deleteCalendarEvent}</button>{/if}
        </ActionMenu>
      {/if}
      <Button tone="icon" label={words.close} onclick={close}><X /></Button>
    </div>
  </header>

  {#if api && (conference || recordMeeting && !meeting.local_job_id && !recordings.some((job) => job.source))}
    <div class="row wrap call-actions">
      {#if conference}
        <Button tone="primary" onclick={() => open(conference)}><Video />{words[joinLabel(conference)]}</Button>
      {/if}
      {#if recordMeeting && !meeting.local_job_id && !recordings.some((job) => job.source)}
        <Button disabled={busy} onclick={() => void perform(() => recordMeeting(meeting))}>
          <Circle />{words.recordThisMeeting}
        </Button>
      {/if}
    </div>
  {/if}
  {#if tags.length || api}
    <div class="tags">
      <RecordingTags {tags} {allTags} colors={tagColors} {words} label={words.editMeetingTags}
        saveTags={api ? saveTags : undefined} {renameTag} setColor={setTagColor} />
    </div>
  {/if}

  <div class="details-grid" class:with-about={showAbout}>
    {#if showAbout}<MeetingAbout description={meeting.description} attendees={meeting.attendees} organizer={meeting.organizer} {words} />{/if}
    <div class="materials-column">
      <MeetingMaterials {recordings} {summaries} attachment={attached} {words} {openRecording} {transcribe} {summarize}
        openAttachment={api ? () => void perform(async () => {
          if (attached?.url) await api.openLink(attached.url)
          else await api.openMeetingFile(meeting.id)
        }) : undefined} addActions={api && !meeting.local_job_id ? materialActions : undefined} />
      {#if editing === 'link'}
        <form class="edit-form" onsubmit={(event) => {
          event.preventDefault()
          void perform(() => attach({ url: link.trim() }))
        }}>
          <label class="field">{words.attachTranscriptLink}<input type="url" required bind:value={link} /></label>
          <Button type="submit" disabled={busy}>{words.save}</Button>
          <Button onclick={() => { editing = undefined }}>{words.cancel}</Button>
        </form>
      {/if}
      {#if suggestions?.length && !attached && !recordings.some((job) => job.result)}
        <div class="suggestions">
          <h3>{words.matchingMeetingFiles}</h3>
          {#each suggestions as item (item.path)}
            <Button disabled={busy || (item.kind === 'media' && !!meeting.local_job_id)}
              onclick={() => void perform(() => item.kind === 'media' ? importRecording(item.path) : attach({ path: item.path }))}>
              {#if item.kind === 'media'}<Captions />{:else}<FileText />{/if}{item.name}
            </Button>
          {/each}
        </div>
      {/if}
    </div>
  </div>
  {#if error}<p role="alert" class="meeting-error">{error}</p>{/if}
  {#if notice}<p role="status">{notice}</p>{/if}
</div>

{#snippet materialActions()}
  {#if api}
    <button type="button" role="menuitem" tabindex="-1" disabled={busy} onclick={() => void perform(async () => {
      const path = await api.choose('media')
      if (path) await importRecording(path)
    })}><Captions />{words.chooseMeetingRecording}</button>
    <button type="button" role="menuitem" tabindex="-1" disabled={busy} onclick={() => void perform(async () => {
      const path = await api.choose('transcript')
      if (path) await attach({ path })
    })}><FileText />{words.attachTranscriptFile}</button>
    <button type="button" role="menuitem" tabindex="-1" disabled={busy}
      onclick={() => { editing = 'link' }}><Link2 />{words.attachTranscriptLink}</button>
    {#if !meeting.all_day}
      <button type="button" role="menuitem" tabindex="-1" disabled={busy} onclick={() => void perform(async () => {
        if (!folderToScan) {
          const directory = await api.choose('directory')
          if (!directory) return
          await api.call('preferences', { values: { meeting_files_dir: directory } })
          sourceFolder = directory
        }
        await findFiles()
        if (!suggestions?.length) notice = words.noMatchingMeetingFiles
      })}><FolderOpen />{folderToScan ? words.findMeetingFiles : words.chooseMeetingFilesFolder}</button>
    {/if}
  {/if}
{/snippet}

<style>
  .meeting-info { font-size: 13px; min-width: 0; }
  .meeting-header { display: flex; justify-content: space-between; gap: 8px; align-items: flex-start; flex-wrap: wrap; }
  h2 { font-size: 23px; overflow-wrap: anywhere; }
  .meta { color: var(--muted); font-size: 12px; margin-top: 6px; display: flex; gap: 7px; flex-wrap: wrap; }
  .meta span + span { border-left: 1px solid var(--line-strong); padding-left: 8px; overflow-wrap: anywhere; }
  .meeting-controls { display: flex; gap: 3px; align-items: center; }
  .meeting-controls :global(.button) { min-height: 31px; font-size: 12px; padding: 0 6px; }
  .meeting-controls :global(.button.icon) { width: 32px; }
  .meeting-info :global(.button) { white-space: normal; text-align: left; max-width: 100%; }
  .call-actions, .tags { margin-top: 13px; }
  .details-grid { border-top: 1px solid var(--line); padding-top: 15px; margin-top: 16px; }
  .details-grid.with-about { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.5fr); gap: 18px; }
  .with-about > .materials-column { border-left: 1px solid var(--line); padding-left: 16px; }
  .materials-column { min-width: 0; }
  .edit-form { display: flex; flex-wrap: wrap; gap: 6px; align-items: end; margin-top: 9px; }
  .edit-form label { flex: 1 1 165px; }
  .suggestions { display: grid; gap: 6px; margin-top: 12px; }
  .meeting-error { color: var(--danger); margin-top: 9px; }
  [role=status] { margin-top: 8px; }
  @media (max-width: 700px) { .details-grid.with-about { grid-template-columns: minmax(0, 1fr); } }
  :global(.meeting-presentation.side) h2 { font-size: 18px; }
  :global(.meeting-presentation.side) .details-grid.with-about { grid-template-columns: minmax(0, 1fr); }
  :global(.meeting-presentation.side) .materials-column { border-left: 0; padding-left: 0; }
</style>
