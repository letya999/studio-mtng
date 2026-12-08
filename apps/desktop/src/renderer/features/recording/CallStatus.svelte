<script lang="ts">
  import { Circle } from '@lucide/svelte'
  import { untrack } from 'svelte'
  import type { DetectedCall, Locale, Snapshot } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import { time } from '../../shared/dates'
  import Button from '../../shared/ui/Button.svelte'
  import Modal from '../../shared/ui/Modal.svelte'

  let { calls = [], recording, browserRequest, elapsed = '', source = '', locale, zone, words, busy = false, hideRecording = false, start }: {
    calls?: DetectedCall[]; recording?: Snapshot['recording']; elapsed?: string
    browserRequest?: { id: string }
    source?: string; locale: Locale; zone: string; words: Words; busy?: boolean; hideRecording?: boolean
    start: (call: string, event: string) => void | Promise<void>
  } = $props()
  const active = $derived(calls.find((call) => call.id === recording?.call))
  const title = $derived(typeof recording?.metadata?.title === 'string' ? recording.metadata.title : '')
  let dismissed = $state<string[]>([])
  let choices = $state<Record<string, string>>({})
  let submitting = $state(false)
  let failure = $state('')
  const offers = $derived(calls.filter((call) => call.offer && call.state !== 'ended'))
  const requested = $derived(offers.find((call) => call.id === browserRequest?.id && !dismissed.includes(call.id)))
  const prompt = $derived(recording?.active || (offers.length === 1 && typeof offers[0].auto_event === 'string')
    ? undefined : requested ?? offers.find((call) => !dismissed.includes(call.id)))
  $effect(() => {
    const id = browserRequest?.id
    if (id) dismissed = untrack(() => dismissed.filter((dismissedId) => dismissedId !== id))
  })

  function dismiss(id: string) {
    dismissed = [...dismissed, id]
    failure = ''
  }

  async function confirm(id: string, event: string) {
    if (submitting) return
    submitting = true
    failure = ''
    try { await start(id, event); dismiss(id) }
    catch (error) { failure = String((error as Error).message ?? error) }
    finally { submitting = false }
  }
</script>

{#if recording?.active && !hideRecording}
  <div class="call-status row wrap" role="status">
    <Circle class="live-dot" fill="currentColor" />
    <strong>{title || words.recording}</strong>
    <span class="muted">{source}</span>
    {#if elapsed}<span class="mono">{elapsed}</span>{/if}
    {#if active?.state === 'reconnecting'}<span>{words.callReconnecting}</span>{/if}
  </div>
{/if}
{#if prompt}
  {@const call = prompt}
  {@const choicesForCall = call.meetings.filter((event) => event.mode !== 'off')}
  {@const selected = choices[call.id]}
  {@const event = selected !== undefined && (selected === '' || choicesForCall.some((item) => item.id === selected))
    ? selected : choicesForCall.length === 1 && !call.time_match ? choicesForCall[0].id : ''}
  <Modal title={words.callRecordTitle} label={words.close} close={() => { if (!submitting) dismiss(call.id) }}>
    <div class="call-offer stack" data-log="call-offer">
      <p>{call.client} · {call.state === 'reconnecting' ? words.callReconnecting : words.callStarted}</p>
      {#if choicesForCall.length}
        <label class="field">{words.callPickMeeting}
          <select value={event} disabled={busy || submitting}
            onchange={(change) => { choices[call.id] = change.currentTarget.value }}>
            <option value="">{call.without_event ? words.callWithoutEvent : words.callPickMeeting}</option>
            {#each choicesForCall as meeting (meeting.id)}
              <option value={meeting.id}>{time(meeting.start, locale, zone)} · {meeting.title || words.noMeeting} · {meeting.calendar_name}</option>
            {/each}
          </select>
        </label>
        {#if call.time_match}<p class="muted small">{words.callEventByTime}</p>{/if}
      {:else}<p class="muted">{words.callNoMeeting}</p>{/if}
      {#if failure}<p role="alert">{failure}</p>{/if}
      <div class="row wrap call-actions">
        <Button disabled={submitting} onclick={() => dismiss(call.id)}>{words.cancel}</Button>
        <Button tone="primary" disabled={busy || submitting || call.state !== 'active' || !event && !call.without_event}
          onclick={() => void confirm(call.id, event)}>
          {event || !call.without_event ? words.startRecording : words.callRecordWithoutEvent}
        </Button>
      </div>
    </div>
  </Modal>
{/if}

<style>
  .call-status { padding: 8px 14px; gap: 8px 12px; background: var(--surface); border-bottom: 1px solid var(--line); }
  .call-status :global(.live-dot) { width: 10px; height: 10px; color: var(--danger); }
  .call-offer { gap: 14px; }
  .call-offer p { margin: 0; overflow-wrap: anywhere; }
  .call-offer select { width: 100%; min-width: 0; }
  .call-actions { justify-content: flex-end; gap: 8px; margin-top: 4px; }
</style>
