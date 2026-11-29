<script lang="ts">
  import { CalendarDays, Captions, Copy, FileText, FolderOpen, FolderPlus, Pencil, RefreshCw, Sparkles, Trash2, UserRound, X } from '@lucide/svelte'
  import type { Component } from 'svelte'
  import type { Desktop, Job, Meeting, Task } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import ActionMenu from '../../shared/ui/ActionMenu.svelte'
  import type { ExtraAction } from './extraAction'

  const icons: Record<ExtraAction['icon'], Component> = {
    calendar: CalendarDays, folderPlus: FolderPlus, folder: FolderOpen,
    copy: Copy, user: UserRound,
  }

  let { job, task, linked, api, words, act, showMeeting, summarize, remove, transcribe, rename, extra = [], summaryRunning = false }: {
    job: Job; task?: Task; linked?: Meeting; api?: Desktop; words: Words
    act: (fn: () => Promise<unknown>) => Promise<void>
    showMeeting: (event: Meeting) => void
    summarize?: () => void; remove?: () => void; transcribe?: () => Promise<void> | void
    rename?: () => void; extra?: ExtraAction[]; summaryRunning?: boolean
  } = $props()
  const summarizing = $derived(summaryRunning || task?.kind === 'summary' && task.state === 'running')
  const instance = $props.id()
</script>

<ActionMenu id={'recording-actions-' + job.id + '-' + (task?.id ?? 'job') + '-' + instance} label={words.rowActions}>
  {#if linked}
    <button type="button" role="menuitem" tabindex="-1" data-log="recording.linked-event"
      onclick={() => showMeeting(linked)}>
      <CalendarDays />{words.showLinkedMeeting}
    </button>
  {/if}
  {#if rename}
    <button type="button" role="menuitem" tabindex="-1" data-log="recording.rename" onclick={rename}>
      <Pencil />{words.renameRecording}
    </button>
  {/if}
  {#each extra as item, index (item.label + index)}
    {@const Icon = icons[item.icon]}
    <button type="button" role="menuitem" tabindex="-1" disabled={item.disabled} onclick={item.onclick}>
      <Icon />{item.label}
    </button>
  {/each}
  {#if api}
    {#if job.result && !(task?.kind === 'summary' && task.action)}
      <button type="button" role="menuitem" tabindex="-1" data-log="recording.summarize"
        disabled={summarizing} onclick={summarize}>
        <Sparkles />{words.sendSummary}
      </button>
      <button type="button" role="menuitem" tabindex="-1" data-log="recording.reveal-transcript"
        onclick={() => void act(() => api.reveal(job.id, 'result'))}>
        <FileText />{words.revealText}
      </button>
    {/if}
    <button type="button" role="menuitem" tabindex="-1" data-log="recording.reveal-source"
      onclick={() => void act(() => api.reveal(job.id, 'source'))}>
      <FolderOpen />{words.revealVideo}
    </button>
    {#if task?.kind === 'summary' && task.action}
      <button type="button" role="menuitem" tabindex="-1" data-log="task.summary-retry" onclick={summarize}>
        <Sparkles />{task.action === 'retry_summary' ? words.retry : words.sendSummary}
      </button>
    {:else if ['queued', 'running'].includes(job.state)}
      <button type="button" role="menuitem" tabindex="-1" data-log="recording.cancel"
        onclick={() => void act(() => api.call('cancel', { id: job.id }))}>
        <X />{words.cancel}
      </button>
    {:else if task?.diarization_state === 'failed'}
      <button type="button" role="menuitem" tabindex="-1" data-log="task.rediarize"
        onclick={() => void act(() => api.call('rediarize', { id: job.id }))}>
        <RefreshCw />{words.retry} · {words.diarization}
      </button>
    {:else if ['inbox', 'failed', 'cancelled'].includes(job.state) && transcribe}
      <button type="button" role="menuitem" tabindex="-1" data-log="recording.transcribe"
        onclick={() => void act(async () => { await transcribe() })}>
        <Captions />{job.state === 'inbox' ? words.transcribe : words.retry}
      </button>
    {/if}
    {#if task && (task.state === 'failed' || task.diarization_state === 'failed')}
      <hr />
      <button type="button" role="menuitem" tabindex="-1" class="transcript-danger" data-log="task.delete"
        onclick={remove}><Trash2 />{words.deleteTask}</button>
    {:else if !task && remove}
      <hr />
      <button type="button" role="menuitem" tabindex="-1" class="transcript-danger" data-log="recording.delete-transcript"
        onclick={remove}><Trash2 />{words.deleteTranscript}</button>
    {/if}
  {/if}
</ActionMenu>

<style>
  .transcript-danger { color: var(--danger); }
</style>
