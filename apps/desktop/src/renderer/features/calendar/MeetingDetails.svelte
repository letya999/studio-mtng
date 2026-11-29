<script lang="ts">
  import { onMount } from 'svelte'
  import { ArrowUpRight, Captions, ChevronRight, Circle, FileAudio, FileText, FolderOpen, Link2, PanelRight, SquareArrowOutUpRight } from '@lucide/svelte'
  import type { Desktop, Job, Locale, Meeting, MeetingFile, SuggestedMeetingFile } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import { meetingTime, shortDate, zoneOption } from '../../shared/dates'
  import Button from '../../shared/ui/Button.svelte'

  let { meeting, calendar, account, zone, locale, words, api, folder, alternate, switchView, importRecording,
    recordMeeting, tags, saveTags, recordings = [], openRecording, recordingLabel }: {
    meeting: Meeting; calendar: string; account?: string; zone: string; locale: Locale; words: Words
    api?: Desktop; folder?: string; alternate: 'dialog' | 'side'; switchView: () => void
    importRecording: (path: string) => Promise<void>
    recordMeeting?: (meeting: Meeting) => Promise<void>
    tags: string[]; saveTags: (tags: string[]) => Promise<void>
    recordings?: Job[]; openRecording?: (job: Job) => void
    recordingLabel?: (job: Job) => string
  } = $props()

  let attached = $state<MeetingFile | null>(null)
  let suggestions = $state<SuggestedMeetingFile[]>()
  let link = $state('')
  let editingLink = $state(false)
  let busy = $state(false)
  let error = $state('')
  let sourceFolder = $state('')
  let editingTags = $state(false)
  let tagText = $state('')
  const folderToScan = $derived(sourceFolder || folder)
  const id = $derived(meeting.id)
  const starts = $derived(meeting.all_day && meeting.start_date
    ? shortDate(meeting.start_date + 'T12:00:00', locale)
    : shortDate(meeting.start, locale, zone))
  const ends = $derived(meeting.all_day && meeting.end_date
    ? shortDate(new Date(new Date(meeting.end_date + 'T12:00:00').getTime() - 86_400_000), locale)
    : shortDate(meeting.end, locale, zone))

  async function perform(task: () => Promise<unknown>) {
    if (busy) return
    busy = true
    error = ''
    try { await task() }
    catch (cause) { error = String((cause as Error).message ?? cause) }
    finally { busy = false }
  }

  onMount(() => {
    if (!api) return
    void perform(async () => {
      attached = await api.call<MeetingFile | null>('meetingFile', { id })
      if (folderToScan) await findFiles()
    })
  })

  async function findFiles() {
    if (api) suggestions = await api.call<SuggestedMeetingFile[]>('suggestMeetingFiles', { id })
  }

  async function attach(values: { path?: string; url?: string }) {
    if (!api) return
    await api.call('attachMeetingFile', { id, ...values })
    attached = await api.call<MeetingFile | null>('meetingFile', { id })
    editingLink = false
    link = ''
  }

  function open(url: string) {
    if (api) void perform(() => api.openLink(url))
  }
</script>

<div class="stack meeting-info">
  <div class="row wrap"><span class="pill info">{calendar}</span>{#if account}<small class="muted">{account}</small>{/if}</div>
  <p class="meeting-when">
    <strong>{starts}{#if ends !== starts} – {ends}{/if}</strong>
    {#if meeting.all_day}<span> · {words.allDay}</span>
    {:else}
      <span> · {meetingTime(meeting.start, meeting.end, zone)}</span>
      <small class="muted">{zoneOption(zone) ?? words.systemZone}</small>
    {/if}
  </p>
  {#if meeting.description}
    <div class="stack detail-section"><h3>{words.description}</h3><p class="meeting-description">{meeting.description}</p></div>
  {/if}
  {#if meeting.attendees.length}
    <div class="stack detail-section"><h3>{words.attendees}</h3><ul>{#each meeting.attendees as person}<li>{person}</li>{/each}</ul></div>
  {/if}
  <div class="stack detail-section">
    <div class="row wrap">
      {#each tags as tag}
        <span class="pill tag">{tag}</span>
      {/each}
      {#if api}<Button onclick={() => { tagText = tags.join(', '); editingTags = !editingTags }}>{words.editMeetingTags}</Button>{/if}
    </div>
    {#if editingTags}
      <form class="link-form" onsubmit={(event) => {
        event.preventDefault()
        void perform(async () => {
          await saveTags(tagText.split(',').map(tag => tag.trim()).filter(Boolean))
          editingTags = false
        })
      }}>
        <label class="field">{words.meetingTags}<input bind:value={tagText} placeholder={words.meetingTagsHint} /></label>
        <Button type="submit" disabled={busy}>{words.save}</Button>
      </form>
    {/if}
  </div>
  {#if recordings.length}
    <div class="stack detail-section">
      <h3>{words.linkedRecordings}</h3>
      <div class="recording-links">
        {#each recordings as recording (recording.id)}
          <button type="button" class="recording-link" onclick={() => openRecording?.(recording)}>
            <FileAudio />
            <span><strong>{recording.title}</strong><small>{recordingLabel?.(recording) ?? words.recording}</small></span>
            <ChevronRight />
          </button>
        {/each}
      </div>
    </div>
  {/if}
  <div class="row wrap">
    {#if meeting.meeting_url}<Button onclick={() => open(meeting.meeting_url)} disabled={!api || busy}><Link2 />{words.openMeetingLink}</Button>{/if}
    {#if meeting.url && meeting.url !== meeting.meeting_url}<Button onclick={() => open(meeting.url)} disabled={!api || busy}><ArrowUpRight />{words.openEvent}</Button>{/if}
    <Button onclick={switchView}>
      {#if alternate === 'dialog'}<SquareArrowOutUpRight />{words.meetingInDialog}
      {:else}<PanelRight />{words.meetingInPanel}{/if}
    </Button>
  </div>
  {#if api}
    <div class="stack transcript-tools">
      <h3>{words.transcript}</h3>
      {#if attached}
        <div class="row wrap">
          <Button disabled={busy} onclick={() => void perform(async () => {
            if (attached?.url) await api.openLink(attached.url)
            else await api.openMeetingFile(id)
          })}><FileText />{attached.name}</Button>
          <Button disabled={busy} onclick={() => void perform(() => attach({}))}>{words.removeTranscriptAttachment}</Button>
        </div>
      {/if}
      <div class="row wrap">
        {#if !meeting.local_job_id}
          {#if recordMeeting}
            <Button tone="primary" disabled={busy}
              onclick={() => void perform(() => recordMeeting(meeting))}><Circle />{words.recordThisMeeting}</Button>
          {/if}
          <Button disabled={busy} onclick={() => void perform(async () => {
            const path = await api.choose('media')
            if (path) await importRecording(path)
          })}><Captions />{words.chooseMeetingRecording}</Button>
        {/if}
        <Button disabled={busy} onclick={() => void perform(async () => {
          const path = await api.choose('transcript')
          if (path) await attach({ path })
        })}><FileText />{words.attachTranscriptFile}</Button>
        <Button disabled={busy} onclick={() => { editingLink = !editingLink }}><Link2 />{words.attachTranscriptLink}</Button>
      </div>
      {#if editingLink}
        <form class="link-form" onsubmit={(event) => {
          event.preventDefault()
          void perform(() => attach({ url: link.trim() }))
        }}>
          <label class="field">{words.attachTranscriptLink}<input type="url" placeholder="https://" required bind:value={link} /></label>
          <Button type="submit" disabled={busy}>{words.save}</Button>
        </form>
      {/if}
      {#if !meeting.all_day}
        <div class="row wrap">
          {#if folderToScan}
            <Button disabled={busy} onclick={() => void perform(findFiles)}><FolderOpen />{words.findMeetingFiles}</Button>
          {:else}
            <Button disabled={busy} onclick={() => void perform(async () => {
              const directory = await api.choose('directory')
              if (!directory) return
              await api.call('preferences', { values: { meeting_files_dir: directory } })
              sourceFolder = directory
              await findFiles()
            })}><FolderOpen />{words.chooseMeetingFilesFolder}</Button>
          {/if}
        </div>
        {#if suggestions?.length}
          <div class="stack suggested-files"><h3>{words.matchingMeetingFiles}</h3>
            {#each suggestions as candidate (candidate.path)}
              <Button disabled={busy || (candidate.kind === 'media' && !!meeting.local_job_id)}
                onclick={() => void perform(() => candidate.kind === 'media' ? importRecording(candidate.path) : attach({ path: candidate.path }))}>
                {#if candidate.kind === 'media'}<FileAudio />{:else}<FileText />{/if}<span>{candidate.name}</span>
              </Button>
            {/each}
          </div>
        {:else if suggestions}<small class="muted">{words.noMatchingMeetingFiles}</small>{/if}
      {/if}
      {#if error}<p class="meeting-error" role="alert">{error}</p>{/if}
    </div>
  {/if}
</div>

<style>
  .meeting-info { overflow-wrap: anywhere; font-size: 13px; }
  .meeting-info :global(.button) { white-space: normal; text-align: left; max-width: 100%; }
  .meeting-info :global(.button > svg) { flex: 0 0 auto; }
  .meeting-when small { display: block; margin-top: 3px; }
  .meeting-description { white-space: pre-wrap; color: var(--muted); }
  .detail-section h3, .transcript-tools h3 { font-size: 13px; }
  .meeting-info ul { padding: 0 0 0 17px; margin: 0; color: var(--muted); }
  .transcript-tools { border-top: 1px solid var(--line); padding-top: 13px; }
  .link-form { display: flex; flex-wrap: wrap; align-items: end; gap: 7px; }
  .link-form label { flex: 1; }
  .suggested-files { align-items: start; }
  .suggested-files span { text-align: left; overflow-wrap: anywhere; min-width: 0; }
  .meeting-error { color: var(--danger); }
  .tag { border: 1px solid var(--line); overflow-wrap: anywhere; max-width: 100%; }
  .recording-links { display: grid; gap: 7px; }
  .recording-link { display: grid; grid-template-columns: auto minmax(0, 1fr) auto; align-items: center;
    gap: 9px; width: 100%; padding: 9px 10px; border: 1px solid var(--line); border-radius: 8px;
    background: transparent; text-align: left; }
  .recording-link:hover { background: var(--hover); }
  .recording-link span { display: grid; gap: 2px; min-width: 0; }
  .recording-link strong { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .recording-link small { color: var(--muted); }
  .recording-link :global(svg) { color: var(--muted); }
</style>
