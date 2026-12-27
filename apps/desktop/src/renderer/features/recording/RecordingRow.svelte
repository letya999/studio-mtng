<script lang="ts">
  import { FileAudio, FileText } from '@lucide/svelte'
  import type { Desktop, Job, Locale, Meeting, Task, TagColor } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import { shortDate } from '../../shared/dates'
  import TagChip from '../../entities/recording/TagChip.svelte'
  import RecordingActions from '../../entities/recording/RecordingActions.svelte'
  import { states } from './jobLabels'

  let { item, section, active, linked, task, tags = [], tagColors = {}, api, words, locale, act,
    select, disabled = false, issue, showMeeting, editAssociation, summarize, remove, transcribe, rename, exportFiles, editTags, discard, merge, cancelJob }: {
    item: Job; section: 'inbox' | 'library'; active: boolean; linked?: Meeting
    task?: Task; tags?: string[]; tagColors?: Record<string, TagColor>
    api?: Desktop; words: Words; locale: Locale; act: (fn: () => Promise<unknown>) => Promise<void>
    select: () => void; disabled?: boolean; issue?: string; showMeeting?: (event: Meeting) => void; summarize?: () => void
    remove?: () => void; transcribe?: () => Promise<void>; rename?: () => void
    exportFiles?: () => void; editAssociation?: () => void; editTags?: () => void
    discard?: () => void; merge?: () => void; cancelJob?: () => void
  } = $props()
  const taskKind = $derived(task?.kind === 'summary' ? words.summaryTask : words.transcriptTask)
  const taskState = $derived(!task ? words[states[item.state]]
    : task.state === 'cancelling' ? words.cancelling : task.state === 'cancelled' ? words.cancelled
    : task.kind === 'summary'
    ? task.state === 'ready' ? words.summaryReady
      : task.state === 'running' ? words.summaryRunning
      : task.state === 'failed' ? words.summaryFailed
      : task.state === 'pending' ? words.queued : words.pending
    : task.stage === 'offline' && task.state === 'queued' ? words.processingOffline
    : task.stage === 'upload' && task.state === 'running' ? words.processingUpload
    : task.diarization_state === 'running' && task.stage === 'identify' ? words.recognizingSpeakers
    : task.diarization_state === 'running'
      ? words.diarization + ' · ' + Math.round((task.diarization_progress ?? 0) * 100) + '%'
      : task.diarization_state === 'queued' ? words.diarization + ' · ' + words.queued
      : task.diarization_state === 'failed' ? words.diarization + ' · ' + words.failed : words[states[item.state]])
</script>

<div class="record-entry" class:active={active}>
  <div class="record-line">
    <button type="button" class="record-row" {disabled} data-log="recording.select" onclick={() => select()}>
      {#if section === 'inbox' && task?.kind !== 'summary'}<FileAudio />{:else}<FileText />{/if}
      <span>
        <strong>{item.title}</strong>
        <small>{task ? taskKind + ' · ' : ''}{shortDate(item.started, locale)} · {taskState}{task?.error ? ' · ' + task.error : ''}</small>
        {#if issue}<small>{issue}</small>{/if}
        {#if !api && item.state === 'running'}<progress value={item.progress} max="1"></progress>{/if}
        {#if section === 'library' && tags.length}
          <span class="tag-row">{#each tags as tag}<TagChip {tag} color={tagColors[tag]} />{/each}</span>
        {/if}
      </span>
    </button>
    {#if showMeeting}
    <RecordingActions job={item} {task} {linked} {api} {words} {act} {showMeeting}
    {editAssociation} {summarize} {remove} {transcribe} {rename} {exportFiles} {editTags} {discard} {merge} {cancelJob} />
    {/if}
  </div>
</div>

<style>
  .record-row { width: 100%; padding: 11px 12px; border: 0; background: transparent; text-align: left; display: flex; gap: 9px; align-items: flex-start; }
  .record-line { display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: center; padding-right: 6px; }
  .record-entry.active { background: var(--accent-soft); }
  .record-row > span { display: grid; gap: 3px; min-width: 0; }
  .record-row strong { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .record-row small { color: var(--muted); }
  .tag-row { display: flex; flex-wrap: wrap; gap: 5px; margin-top: 4px; }
  .record-row:hover { background: var(--soft); }
  .record-row :global(svg) { color: var(--accent); margin-top: 2px; }
</style>
