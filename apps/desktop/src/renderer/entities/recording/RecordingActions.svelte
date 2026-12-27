<script lang="ts">
  import { CalendarDays, Captions, FolderOpen, Link2, Merge, Pencil, RefreshCw, Sparkles, Tags, Trash2, X } from '@lucide/svelte'
  import type { Desktop, Job, Meeting, Task } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import ActionMenu from '../../shared/ui/ActionMenu.svelte'
  let { job, task, linked, api, words, act, showMeeting, editAssociation, summarize, remove, transcribe,
    rename, exportFiles, editTags, discard, merge, cancelJob }: {
    job: Job; task?: Task; linked?: Meeting; api?: Desktop; words: Words
    act: (fn: () => Promise<unknown>) => Promise<void>
    showMeeting: (event: Meeting) => void
    summarize?: () => void; remove?: () => void; transcribe?: () => Promise<void> | void
    rename?: () => void; exportFiles?: () => void; editAssociation?: () => void; editTags?: () => void
    discard?: () => void; merge?: () => void; cancelJob?: () => void
  } = $props()
  const instance = $props.id()
</script>

<ActionMenu id={'recording-actions-' + job.id + '-' + (task?.id ?? 'job') + '-' + instance} label={words.rowActions}>
  {#if linked}
    <button type="button" role="menuitem" tabindex="-1" data-log="recording.linked-event"
      onclick={() => showMeeting(linked)}>
      <CalendarDays />{words.showLinkedMeeting}
    </button>
  {/if}
  {#if editAssociation}
    <button type="button" role="menuitem" tabindex="-1" data-log="recording.edit-association" onclick={editAssociation}>
      <Link2 />{job.event_key ? words.changeCalendarEvent : words.assignCalendarEvent}
    </button>
  {/if}
  {#if rename}
    <button type="button" role="menuitem" tabindex="-1" data-log="recording.rename" onclick={rename}>
      <Pencil />{words.renameRecording}
    </button>
  {/if}
  {#if job.result && exportFiles}
    <button type="button" role="menuitem" tabindex="-1" onclick={exportFiles}>
      <FolderOpen />{words.exportFiles}
    </button>
  {/if}
  {#if editTags}
    <button type="button" role="menuitem" tabindex="-1" onclick={editTags}>
      <Tags />{words.editRecordingTags}
    </button>
  {/if}
  {#if api || cancelJob || transcribe || summarize || discard}
    {#if api && task?.stage === 'offline' && task.state === 'queued'}
      <button type="button" role="menuitem" tabindex="-1" data-log="task.process-here"
        onclick={() => void act(() => api.call('processHere', { id: job.id }))}>
        <Captions />{words.processHere}
      </button>
    {/if}
    {#if api && task?.action === 'cancel'}
      <button type="button" role="menuitem" tabindex="-1" data-log="task.cancel"
        onclick={() => void act(() => api.call('cancelTask', { id: task.id }))}>
        <X />{words.cancelTask}
      </button>
    {:else if task?.kind === 'summary'}
      {#if task.action === 'retry_summary' && summarize}
      <button type="button" role="menuitem" tabindex="-1" data-log="task.summary-retry" onclick={summarize}>
        <Sparkles />{task.action === 'retry_summary' ? words.retry : words.sendSummary}
      </button>
      {/if}
    {:else if (api || cancelJob) && ['queued', 'running'].includes(job.state)}
      <button type="button" role="menuitem" tabindex="-1" data-log="recording.cancel"
        onclick={() => { if (api) void act(() => api.call('cancel', { id: job.id })); else cancelJob?.() }}>
        <X />{words.cancel}
      </button>
    {:else if api && task?.action === 'rediarize'}
      <button type="button" role="menuitem" tabindex="-1" data-log="task.rediarize"
        onclick={() => void act(() => api.call('rediarize', { id: job.id }))}>
        <RefreshCw />{words.retry} · {words.diarization}
      </button>
    {:else if ['inbox', 'failed', 'cancelled'].includes(job.state) && transcribe}
      <button type="button" role="menuitem" tabindex="-1" data-log="recording.transcribe"
        onclick={() => void act(async () => { await transcribe() })}>
        <Captions />{job.state === 'inbox' ? words.transcribe : words.retry}
      </button>
    {:else if summarize && job.result}
      <button type="button" role="menuitem" tabindex="-1" data-log="recording.summarize" onclick={summarize}>
        <Sparkles />{words.sendSummary}
      </button>
    {/if}
    {#if merge}
      <button type="button" role="menuitem" tabindex="-1" onclick={merge}><Merge />{words.mergeRecordings}</button>
    {/if}
    {#if task && (['failed', 'cancelled'].includes(task.state) || task.diarization_state === 'failed')}
      <hr />
      <button type="button" role="menuitem" tabindex="-1" data-log="task.delete"
        onclick={remove}><Trash2 />{words.deleteTask}</button>
    {:else if !task && remove && job.result}
      <hr />
      <button type="button" role="menuitem" tabindex="-1" class="transcript-danger" data-log="recording.delete-transcript"
        onclick={remove}><Trash2 />{words.deleteTranscript}</button>
    {/if}
    {#if discard}
      {#if !(remove && job.result && !task)}<hr />{/if}
      <button type="button" role="menuitem" tabindex="-1" class="transcript-danger"
        data-log="recording.delete" onclick={discard}><Trash2 />{words.deleteRecording}</button>
    {/if}
  {/if}
</ActionMenu>

<style>
  .transcript-danger { color: var(--danger); }
</style>
