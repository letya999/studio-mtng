<script lang="ts">
  import { CalendarDays, Captions, Link2 } from '@lucide/svelte'
  import type { Account, Desktop, Job, Locale, Meeting, Model } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import Button from '../../shared/ui/Button.svelte'
  import Modal from '../../shared/ui/Modal.svelte'
  import { dateLabel, time } from '../../shared/dates'
  import AudioPreview from './AudioPreview.svelte'
  let { job, api, locale, words, models, accounts, defaultModel, candidates, match, accept, close,
    associationOnly = false }: {
    job: Job; locale: Locale; words: Words; models: Model[]; defaultModel: string
    candidates: Meeting[]; match: (url: string) => void
    accept: (metadata: Record<string, unknown>) => void | Promise<void>
    close: () => void; accounts: Account[]; api: Desktop; associationOnly?: boolean
  } = $props()
  let chosen = $state('')
  let title = $state('')
  let description = $state('')
  let attendees = $state('')
  let link = $state('')
  let model = $state('')
  let diarize = $state(true)
  let count = $state<number>()
  let track = $state<number>()
  let summarize = $state(false)
  let saving = $state(false)
  const metadataOnly = $derived(associationOnly || ['queued', 'running', 'ready', 'review'].includes(job.state))
  let initialized = ''

  $effect(() => {
    if (initialized === job.id) return
    initialized = job.id
    title = job.title
    description = job.description
    attendees = job.attendees.join('\n')
    link = job.meeting_url ?? ''
    model = job.model ?? defaultModel
    diarize = Boolean(job.diarize)
    count = job.speaker_count ?? undefined
    track = job.track === null ? undefined : job.track + 1
    chosen = job.event_key ?? ''
    if (!associationOnly && !chosen && job.origin !== 'file' && candidates.length === 1) fill(candidates[0].id)
  })

  function fill(id: string) {
    chosen = id
    const event = candidates.find((row) => row.id === id)
    if (!event) {
      if (associationOnly && !id) { description = ''; attendees = ''; link = '' }
      return
    }
    if (!associationOnly) title = event.title || title
    description = event.description
    attendees = event.attendees.join('\n')
    link = associationOnly ? event.meeting_url : event.meeting_url || link
  }

  async function submit(event: SubmitEvent) {
    event.preventDefault()
    if (saving) return
    saving = true
    try {
      await accept({
        title: title.trim(), description: description.trim(), meeting_url: link.trim(),
        attendees: attendees.split(/[\n;]+/).map((value) => value.trim()).filter(Boolean),
        event_key: chosen || null, ...(metadataOnly ? {} : {
          model, diarize, speaker_count: count ?? null,
          track: track == null ? null : track - 1, summarize,
        }),
      })
    } finally { saving = false }
  }
</script>

<Modal title={associationOnly ? (job.event_key ? words.changeCalendarEvent : words.assignCalendarEvent) :
  job.origin === 'file' || job.state === 'failed' ? words.reviewRecording : words.editMeeting}
  label={words.close} {close}>
  <form class="form" onsubmit={submit}>
    <div class="row wrap record-meta">
      <CalendarDays />
      <strong>{dateLabel(job.started, locale, { day: 'numeric', month: 'long' })}</strong>
      <span class="muted">{time(job.started, locale)}{job.ended ? ` – ${time(job.ended, locale)}` : ''}</span>
      <span class="pill">{job.origin === 'obs' ? words.obsSource : job.origin === 'file' ? words.imported
        : job.origin === 'native' ? words.nativeSource : job.origin}</span>
    </div>
    {#if !metadataOnly}{#key track}
      <AudioPreview {api} id={job.id} track={track == null ? undefined : track - 1} {words} />
    {/key}{/if}
    <label class="field">{words.pickEvent}
      <select value={chosen} onchange={(event) => fill(event.currentTarget.value)}>
        <option value="">{words.noMatch}</option>
        <option value="local">{words.createLocalMeeting}</option>
        {#each candidates as item}
          <option value={item.id}>{time(item.start, locale)} · {item.title || words.noMeeting} · {item.calendar_name}
            · {accounts.find((account) => account.id === item.account)?.email ?? item.account}</option>
        {/each}
      </select>
    </label>
    <div class="row link-row">
      <label class="field">{words.meetingLink}<input bind:value={link} placeholder="https://" /></label>
      <Button onclick={() => match(link)} disabled={!link.trim()}><Link2 />{words.findMeeting}</Button>
    </div>
    {#if !associationOnly}<label class="field">{words.title}<input bind:value={title} required maxlength="160" /></label>{/if}
    <div class="form-grid">
      <label class="field">{words.description}<textarea bind:value={description} rows="3"></textarea></label>
      <label class="field">{words.attendees}<textarea bind:value={attendees} rows="3"></textarea></label>
    </div>
    {#if !metadataOnly}
    <label class="check"><input type="checkbox" bind:checked={summarize} />{words.prepareSummary}</label>
    <label class="field">{words.model}<select bind:value={model}>
      {#each models.filter((item) => item.role !== 'dictation' && (item.quantization || item.id === defaultModel)) as item}
        <option value={item.id}>{item.id}</option>
      {/each}
    </select></label>
    <div class="form-grid">
      <label class="check"><input type="checkbox" bind:checked={diarize} />{words.diarize}</label>
      <label class="field">{words.audioTrack}
        <input type="number" min="1" max="16" bind:value={track} placeholder={words.automatic} />
      </label>
      {#if diarize}<label class="field">{words.speakerCount}
        <input type="number" min="1" max="30" bind:value={count} placeholder={words.automatic} />
      </label>{/if}
    </div>
    {/if}
    <div class="modal-footer">
      <Button onclick={close}>{words.later}</Button>
      <Button type="submit" tone="primary" disabled={saving || !title.trim()}>
        {#if metadataOnly}{words.save}{:else}<Captions />{words.transcribe}{/if}
      </Button>
    </div>
  </form>
</Modal>

<style>
  .record-meta { margin-bottom: 3px; font-size: 13px; }
  .record-meta :global(svg) { color: var(--accent); }
  .link-row { align-items: end; }
  .link-row label { flex: 1; }
</style>
