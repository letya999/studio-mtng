<script lang="ts">
  import { FileAudio, RefreshCw } from '@lucide/svelte'
  import type { Desktop, Job, Locale, Meeting, Snapshot, Task } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import { shortDate, time } from '../../shared/dates'
  import { clockText } from '../../shared/duration'
  import Button from '../../shared/ui/Button.svelte'
  import RecordingActions from '../../entities/recording/RecordingActions.svelte'
  import RecordingMeta from '../../entities/recording/RecordingMeta.svelte'
  import MeetingAbout from '../../entities/meeting/MeetingAbout.svelte'
  import SummaryCard from '../../entities/summary/SummaryCard.svelte'
  import AudioPreview from './AudioPreview.svelte'
  import { stages, states } from './jobLabels'

  let { selected, task, api, snapshot, words, locale, act, openLink, transcribe, showMeeting, remove, rename, summarize, discard }: {
    selected: Job; task?: Task; api?: Desktop; snapshot: Snapshot; words: Words; locale: Locale
    act: (fn: () => Promise<unknown>) => Promise<void>; openLink?: (url: string) => Promise<void>; transcribe?: () => Promise<void>
    showMeeting: (event: Meeting) => void; remove?: () => void; rename?: () => void; summarize?: () => void
    discard?: () => void
  } = $props()
  const linked = $derived(snapshot.events.find((event) => event.id === selected.event_key))
</script>

<div class="stack job-detail">
  <div class="job-heading">
    <div class="stack">
      <p class="small muted">{shortDate(selected.started, locale)} · {time(selected.started, locale)}</p>
      <h2>{selected.title}</h2>
    </div>
    {#if api}
      <RecordingActions job={selected} {task} {linked} {api} {words} {act} {showMeeting}
        {remove} {transcribe} {rename} {summarize} {discard} />
    {/if}
  </div>
  {#if task?.state === 'cancelling' || task?.state === 'cancelled'}
    <span class="pill info">{task.state === 'cancelling' ? words.cancelling : words.cancelled}</span>
  {:else if task?.kind === 'summary'}
    <span class="pill info">{words.summaryTask}</span>
  {:else}
    <span class="pill info">{words[states[selected.state]]}</span>
  {/if}
  {#if (task?.kind === 'summary' || snapshot.summaries?.[selected.id]) && api}
    <SummaryCard summary={snapshot.summaries?.[selected.id]} {words}
      open={() => void act(() => api.call('openSummary', { id: selected.id }))}
      load={(id) => api.call('summaryMarkdown', { id })} openLink={(url) => void act(() => api.openLink(url))} create={summarize} />
  {/if}
  <RecordingMeta job={selected} {snapshot} {locale} {words} {showMeeting}
    openLink={(url) => { if (openLink) void act(() => openLink(url)); else if (api) void act(() => api.openLink(url)) }}
    reveal={(kind) => { if (api) void act(() => api.reveal(selected.id, kind)) }} />
  {#if selected.attendees.length}
    <MeetingAbout description={selected.description} attendees={selected.attendees}
      contacts={selected.attendee_contacts} {words} />
  {/if}
  {#if task?.kind !== 'summary'}
  {#if selected.state === 'running'}
    <div class="row spread">
      <p class="muted">{selected.stage || api ? words[stages[selected.stage ?? 'extract']] : words.running}</p>
      <span class="mono">{Math.round(selected.progress * 100)}%</span>
    </div>
    <progress value={selected.progress} max="1" aria-label={words.running}></progress>
    {#if api && selected.audio_duration}
      <p class="muted">{words.audioProcessed}
        <span class="mono">{clockText(selected.audio_processed)} / {clockText(selected.audio_duration)}</span>
      </p>
    {/if}
  {/if}
  {#if selected.diarization_state === 'running' && selected.stage === 'identify'}
    <p class="muted" role="status">{words.recognizingSpeakers}</p>
  {:else if ['queued', 'running'].includes(selected.diarization_state ?? '')}
    <div class="row spread">
      <p class="muted">{words.diarization}</p>
      <span class="mono">{Math.round((selected.diarization_progress ?? 0) * 100)}%</span>
    </div>
    <progress value={selected.diarization_progress ?? 0} max="1" aria-label={words.diarization}></progress>
  {/if}
  {#if selected.diarization_state === 'failed'}
    <div class="row spread">
      <p class="overflow" role="alert">{words.diarization} · {selected.diarization_error ?? words.failed}</p>
      {#if api}<Button onclick={() => void act(() => api.call('rediarize', { id: selected.id }))}>
        <RefreshCw />{words.retry}
      </Button>{/if}
    </div>
  {/if}
  {#if selected.error}<p class="overflow" role="alert">{selected.error}</p>{/if}
  {#if api && selected.error?.includes('Locate file')}
    <Button onclick={() => void act(async () => {
      const media = await api.choose('media')
      if (media) await api.call('locateSource', { id: selected.id, media, queue: true })
    })}><FileAudio />{words.locateFile}</Button>
  {/if}
  {#if api && ['failed', 'cancelled'].includes(selected.state)}
    {#key selected.id}<AudioPreview {api} id={selected.id} track={selected.track ?? undefined} {words} />{/key}
  {/if}
  {/if}
</div>

<style>
  .job-detail { padding: 20px; }
  .job-heading { display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: start; gap: 8px; }
  .job-heading .stack { gap: 4px; }
  .job-heading h2 { overflow-wrap: anywhere; }
  .job-detail .pill { align-self: flex-start; }
</style>
