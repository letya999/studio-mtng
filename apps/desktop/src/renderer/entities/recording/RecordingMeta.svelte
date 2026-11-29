<script lang="ts">
  import { CalendarDays, ExternalLink, FolderOpen } from '@lucide/svelte'
  import type { Job, Locale, Meeting, Snapshot } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import { meetingTime, shortDate } from '../../shared/dates'
  import Button from '../../shared/ui/Button.svelte'
  import { clockText } from '../../shared/duration'
  let { job, snapshot, locale, words, audioDuration, showMeeting, openLink, reveal, saveTags, renameTag }: {
    job: Job; snapshot: Snapshot; locale: Locale; words: Words; audioDuration?: number | null
    showMeeting: (event: Meeting) => void; openLink: (url: string) => void
    reveal?: (kind: 'source' | 'result' | 'summary') => void
    saveTags?: (tags: string[]) => Promise<void>; renameTag?: (oldTag: string, newTag: string) => Promise<void>
  } = $props()
  let editingTags = $state(false)
  let tagText = $state('')
  let renameFrom = $state('')
  let renameTo = $state('')
  let tagBusy = $state(false)
  let tagError = $state('')
  const tags = $derived(snapshot.recording_tags?.[job.id] ?? [])
  const allTags = $derived([...new Set(Object.values(snapshot.recording_tags ?? {}).flat())].sort((a, b) => a.localeCompare(b)))
  const event = $derived(snapshot.events.find((item) => item.id === job.event_key))
  const key = $derived(event ? event.account + '/' + event.calendar : '')
  const calendar = $derived(snapshot.calendars.find((item) => item.account + '/' + item.id === key))
  const zone = $derived(snapshot.settings.calendar_zones?.[key] ?? calendar?.timeZone ?? snapshot.settings.calendar_zone ?? 'local')
  const duration = $derived(audioDuration ?? job.audio_duration ??
    (job.ended ? (Date.parse(job.ended) - Date.parse(job.started)) / 1000 : 0))
  const links = $derived([
    { url: event?.url, name: words.eventLink },
    { url: event?.meeting_url || job.meeting_url, name: words.callLink },
  ])
  const materials = $derived([
    { kind: 'source' as const, label: words.video, path: job.video_path, url: job.video_url },
    { kind: 'result' as const, label: words.textFile, path: job.transcript_path },
    { kind: 'summary' as const, label: words.summaryTask, path: job.summary_path },
  ].filter((item) => item.path || item.url))

  function splitTags(text: string) {
    return text.split(',').map((tag) => tag.trim()).filter(Boolean)
  }

  function editTags() {
    tagText = tags.join(', ')
    renameFrom = allTags[0] ?? ''
    renameTo = ''
    tagError = ''
    editingTags = !editingTags
  }

  async function performTagEdit(task: () => Promise<void>) {
    if (tagBusy) return false
    tagBusy = true
    tagError = ''
    try {
      await task()
      return true
    } catch (cause) {
      tagError = String((cause as Error).message ?? cause)
      return false
    } finally { tagBusy = false }
  }

  function submitTags() {
    if (!saveTags) return
    void performTagEdit(() => saveTags(splitTags(tagText))).then((done) => {
      if (done) editingTags = false
    })
  }

  function submitRename() {
    const next = renameTo.trim()
    if (!renameTag || !renameFrom || !next) return
    void performTagEdit(() => renameTag(renameFrom, next)).then((done) => {
      if (done) renameTo = ''
    })
  }
</script>

{#if duration > 0}<p class="small muted">{words.recordingDuration} <strong class="mono">{clockText(duration)}</strong></p>{/if}
<div class="recording-tags">
  <div class="row wrap">
    {#each tags as tag}<span class="pill">{tag}</span>{/each}
    {#if saveTags}<button type="button" class="text-link" onclick={editTags}>{words.editRecordingTags}</button>{/if}
  </div>
  {#if editingTags}
    <form class="tag-edit" onsubmit={(event) => { event.preventDefault(); submitTags() }}>
      <label class="field">{words.recordingTags}
        <input bind:value={tagText} placeholder={words.meetingTagsHint} maxlength="400" />
      </label>
      <div class="row wrap">
        <Button type="submit" tone="primary" disabled={tagBusy}>{words.save}</Button>
        <Button type="button" disabled={tagBusy} onclick={() => { editingTags = false }}>{words.cancel}</Button>
      </div>
    </form>
    {#if tagError}<p class="error small">{tagError}</p>{/if}
    {#if renameTag && allTags.length}
      <form class="tag-rename" onsubmit={(event) => { event.preventDefault(); submitRename() }}>
        <span class="small muted">{words.renameTagEverywhere}</span>
        <div class="tag-rename-row">
          <select bind:value={renameFrom} aria-label={words.renameTagEverywhere}>
            {#each allTags as tag}<option value={tag}>{tag}</option>{/each}
          </select>
          <input bind:value={renameTo} placeholder={words.newTagName} aria-label={words.newTagName} maxlength="50" />
          <Button type="submit" disabled={tagBusy || !renameFrom || !renameTo.trim()}>{words.renameTag}</Button>
        </div>
      </form>
    {/if}
  {/if}
</div>
<div class="linked-event">
  <CalendarDays />
  <div class="stack">
    {#if event}
      <small class="muted">{words.linkedCalendar} · {snapshot.settings.calendar_labels?.[key] || event.calendar_name}</small>
      <button type="button" class="text-link event-title" onclick={() => showMeeting(event)}>{event.title || words.noMeeting}</button>
      <small class="muted">{event.start_date ?? shortDate(event.start, locale, zone)} ·
        {event.all_day ? words.allDay : meetingTime(event.start, event.end, zone)}</small>
    {:else}<small class="muted">{words.noLinkedEvent}</small>{/if}
    {#if links.some((item) => item.url)}
      <div class="row wrap">
        {#each links as { url, name }}
          {#if url}<button class="text-link" type="button" onclick={() => openLink(url)}>{name}<ExternalLink /></button>{/if}
        {/each}
      </div>
    {/if}
    {#if materials.length}
      <div class="materials">
        <small class="muted">{words.filesLocation}</small>
        {#each materials as item}
          <div class="material">
            <span class="material-label">{item.label}</span>
            {#if item.path}<small class="mono material-path">{item.path}</small>{/if}
            {#if item.url}<button class="text-link" type="button" onclick={() => openLink(item.url!)}>{item.url}<ExternalLink /></button>{/if}
            {#if reveal && item.path}
              <button class="text-link reveal" type="button" title={item.kind === 'summary' ? words.revealSummary : item.kind === 'result' ? words.revealText : words.revealVideo}
                onclick={() => reveal?.(item.kind)}><FolderOpen /></button>
            {/if}
          </div>
        {/each}
      </div>
    {/if}
  </div>
</div>

<style>
  .linked-event { display: grid; grid-template-columns: auto minmax(0, 1fr); align-items: start;
    gap: 9px; padding: 9px 11px; border: 1px solid var(--line); border-radius: 7px; }
  .linked-event > :global(svg) { color: var(--muted); }
  .linked-event .stack { gap: 4px; overflow-wrap: anywhere; }
  .event-title { font-weight: 650; width: fit-content; text-align: left; }
  .text-link { display: inline-flex; align-items: center; gap: 4px; width: fit-content;
    padding: 0; border: 0; background: transparent; color: var(--accent); font-size: 12px; }
  .text-link:hover { text-decoration: underline; }
  .text-link :global(svg) { width: 12px; height: 12px; }
  .recording-tags { display: grid; gap: 8px; margin: 2px 0 8px; }
  .recording-tags .text-link { font-weight: 620; }
  .tag-edit, .tag-rename { display: grid; gap: 8px; padding: 9px 11px; border: 1px solid var(--line); border-radius: 7px; background: var(--soft); }
  .tag-rename-row { display: grid; grid-template-columns: minmax(110px, 180px) minmax(130px, 1fr) auto; gap: 8px; align-items: center; }
  .materials { display: grid; gap: 4px; }
  .material { display: grid; grid-template-columns: auto minmax(0, 1fr) auto; gap: 6px; align-items: baseline; }
  .material-label { font-size: 11px; color: var(--muted); white-space: nowrap; }
  .material-path { overflow-wrap: anywhere; color: var(--text); }
  .material .reveal { align-self: start; }
</style>
