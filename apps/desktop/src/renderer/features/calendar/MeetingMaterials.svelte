<script lang="ts">
  import { ChevronDown, FileText, FolderOpen, Headphones, Sparkles } from '@lucide/svelte'
  import type { Snippet } from 'svelte'
  import type { Job, MeetingFile, MeetingSummary } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import { clockText } from '../../shared/duration'
  import ActionMenu from '../../shared/ui/ActionMenu.svelte'
  import MeetingMaterialRow from './MeetingMaterialRow.svelte'

  type Destination = 'library' | 'recording' | 'transcript' | 'summary'
  let { recordings, summaries, attachment, words, openRecording, openAttachment, transcribe, summarize, addActions }: {
    recordings: Job[]; summaries: Record<string, MeetingSummary>; attachment?: MeetingFile | null; words: Words
    openRecording?: (job: Job, destination: Destination) => void
    openAttachment?: () => void; transcribe?: (job: Job) => void; summarize?: (job: Job) => void
    addActions?: Snippet
  } = $props()
  const id = $props.id()
  const onlyRecord = $derived(recordings.length === 1 ? recordings[0] : undefined)
  const hasTranscript = $derived(Boolean(attachment || recordings.some((job) => job.result)))
  const processing = $derived(recordings.some((job) => job.state === 'queued' || job.state === 'running'))
  const canAdd = $derived(Boolean(addActions && !hasTranscript && !processing))

</script>

<section class="materials">
  <header>
    <h3>{words.meetingMaterials}</h3>
    {#if onlyRecord?.result && openRecording}
      <button type="button" class="library" onclick={() => openRecording(onlyRecord, 'library')}>
        {words.goToLibraryRecording}<FolderOpen />
      </button>
    {/if}
  </header>
  {#each recordings as job (job.id)}
    {@const summary = summaries[job.id]}
    <div class="collection">
      {#if !onlyRecord}<h4>{job.title}</h4>{/if}
      <div class="rows">
        {#if job.source}
          <MeetingMaterialRow icon={Headphones} name={words.meetingAudio}
            detail={job.audio_duration == null ? undefined : clockText(job.audio_duration)}
            activate={openRecording && (() => openRecording(job, 'recording'))} />
        {/if}
        {#if job.result}
          <MeetingMaterialRow icon={FileText} name={words.transcript} detail={words.speakerTranscript}
            activate={openRecording && (() => openRecording(job, 'transcript'))} />
        {:else if job.state === 'queued' || job.state === 'running'}
          <MeetingMaterialRow icon={FileText} name={words.transcript}
            detail={job.state === 'queued' ? words.queued : words.running + ' · ' + Math.round(job.progress * 100) + '%'} />
        {:else if job.source && !attachment && transcribe}
          <MeetingMaterialRow icon={FileText} name={words.transcript}
            detail={job.state === 'failed' ? job.error || words.failed : undefined}
            problem={job.state === 'failed'} action={job.state === 'failed' ? words.retry : words.transcribe}
            activate={() => transcribe(job)} />
        {/if}
        {#if (summary?.status === 'ready' && summary.available) || job.summary_url}
          <MeetingMaterialRow icon={Sparkles} name={words.summaryTask}
            activate={openRecording && (() => openRecording(job, 'summary'))} />
        {:else if summary?.status === 'running'}
          <MeetingMaterialRow icon={Sparkles} name={words.summaryTask} detail={words.summaryRunning} />
        {:else if job.result && summarize}
          <MeetingMaterialRow icon={Sparkles} name={words.summaryTask}
            detail={summary?.status === 'failed' ? summary.error || words.summaryFailed : undefined}
            problem={summary?.status === 'failed'} action={summary?.status === 'failed' ? words.retry : words.sendSummary}
            activate={() => summarize(job)} />
        {/if}
      </div>
      {#if !onlyRecord && job.result && openRecording}
        <button type="button" class="library" onclick={() => openRecording(job, 'library')}>
          {words.goToLibraryRecording}<FolderOpen />
        </button>
      {/if}
    </div>
  {/each}
  {#if attachment}
    <div class="rows collection">
      <MeetingMaterialRow icon={FileText} name={words.transcript} detail={attachment.name} activate={openAttachment} />
    </div>
  {/if}
  {#if !recordings.length && !attachment || canAdd}
    <div class="empty-materials">
      {#if !recordings.length && !attachment}<span>{words.noMeetingMaterials}</span>{/if}
      {#if canAdd}
        <ActionMenu id={'add-meeting-material-' + id} label={words.addMeetingMaterial}
          log="calendar.add-material" text>
          {@render addActions?.()}
        </ActionMenu>
      {/if}
    </div>
  {/if}
</section>

<style>
  .materials { min-width: 0; }
  header { display: flex; align-items: center; flex-wrap: wrap; justify-content: space-between; gap: 4px 10px; margin-bottom: 7px; }
  h3, h4 { font-size: 13px; }
  h4 { margin: 0 0 6px; overflow-wrap: anywhere; }
  .collection + .collection { margin-top: 11px; }
  .rows { border: 1px solid var(--line-strong); border-radius: 7px; overflow: hidden; background: var(--soft); }
  .rows:empty { display: none; }
  .rows :global(button:focus-visible) { outline-offset: -2px; }
  .library { display: inline-flex; gap: 5px; align-items: center; padding: 0; min-height: 24px; text-align: left; border: 0; background: transparent; color: var(--accent); font-size: 12px; }
  .library :global(svg) { width: 13px; height: 13px; }
  .empty-materials { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 6px; color: var(--muted); }
  .collection + .empty-materials { justify-content: flex-end; margin-top: 8px; }
</style>
