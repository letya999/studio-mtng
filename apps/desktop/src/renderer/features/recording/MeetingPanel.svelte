<script lang="ts">
  import { BookmarkPlus, ChevronDown, ChevronUp, MoveRight, Pencil, Plus, X } from '@lucide/svelte'
  import type { AgendaItem, LiveMeetingText, MeetingPanel } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import MeetingTimeline from '../../entities/meeting/MeetingTimeline.svelte'
  import { clockText } from '../../shared/duration'
  import Button from '../../shared/ui/Button.svelte'

  let { panel, title, source, reconnecting = false, live, elapsed, words, save, toolsOnly = false }: {
    panel: MeetingPanel; title: string; source: string; reconnecting?: boolean
    live?: LiveMeetingText; elapsed: number; words: Words
    save: (action: 'mark' | 'note' | 'agenda' | 'next', data?: Record<string, unknown>) => Promise<void>
    toolsOnly?: boolean
  } = $props()
  let expanded = $state(false)
  let tab = $state<'agenda' | 'notes'>('agenda')
  let pending = $state(false)
  let problem = $state('')
  let note = $state('')
  let editing = $state<AgendaItem[]>()
  let series = $state(false)
  let liveFeed = $state<HTMLDivElement>()
  let followLive = true
  const current = $derived(panel.agenda[panel.agenda_index])
  const next = $derived(panel.agenda[panel.agenda_index + 1])
  const itemElapsed = $derived(Math.max(0, elapsed - panel.agenda_started))
  const liveStatus = $derived(live?.state === 'lagging' ? words.meetingLiveLag
    : live?.state === 'warming' ? words.meetingLiveWarming
    : live?.state === 'disabled' ? words.meetingLiveDisabled
    : !live || live.state === 'unavailable' ? words.meetingLiveUnavailable
    : !live.lines.length ? words.meetingLiveWaiting : '')

  $effect(() => {
    if (!live?.lines.length || !liveFeed || !followLive) return
    const feed = liveFeed
    const frame = requestAnimationFrame(() => { feed.scrollTop = feed.scrollHeight })
    return () => cancelAnimationFrame(frame)
  })

  async function update(action: 'mark' | 'note' | 'agenda' | 'next', data?: Record<string, unknown>) {
    pending = true
    problem = ''
    try {
      await save(action, data)
      if (action === 'note') note = ''
      if (action === 'agenda') { editing = undefined; series = false }
    } catch (error) { problem = (error as Error).message }
    finally { pending = false }
  }
</script>

<div class="meeting-panel">
  <div class="bar">
    <div class="recording-status" role="status" aria-live="off">
      <span class="live-dot" aria-label={words.recording} role="img"></span>
      <div class="recording-title">
        <div class="row recording-heading">
          <strong title={title || undefined}>{title || words.recording}</strong>
          <time class="timer">{clockText(elapsed)}</time>
        </div>
        <span title={source}>{reconnecting ? words.callReconnecting : source}</span>
      </div>
    </div>
    <div class="row controls">
      <Button disabled={pending} onclick={() => void update('mark')}><BookmarkPlus />{words.markMoment}</Button>
      {#if !toolsOnly}<Button expanded={expanded} onclick={() => { expanded = !expanded; if (expanded) followLive = true }}>
        {expanded ? words.hideMeetingPanel : words.meetingPanel}
        {#if expanded}<ChevronUp />{:else}<ChevronDown />{/if}
      </Button>{/if}
    </div>
  </div>
  {#if problem}<small class="problem" role="alert">{problem}</small>{/if}

  {#if expanded || toolsOnly}
    <div class="body" class:tools-only={toolsOnly}>
      {#if !toolsOnly}
      <section class="transcript" aria-label={words.meetingLiveText}>
        <h2>{words.meetingLiveText}</h2>
        {#if liveStatus}<small class="muted live-status" role="status">{liveStatus}</small>{/if}
        <div class="feed" bind:this={liveFeed} onscroll={(event) => {
          const node = event.currentTarget
          followLive = node.scrollHeight - node.clientHeight - node.scrollTop < 24
        }}>
          <ul>
            {#each live?.lines ?? [] as line}
              <li class:draft={line.draft}>
                <div class="line-meta">
                  <time>{clockText(line.offset)}</time>
                  <span>{line.track === 'microphone' ? words.liveMicrophone : words.liveCallAudio}</span>
                  {#if line.draft}<span class="draft-state">{words.liveDraft}</span>{/if}
                </div>
                <p>{line.text}</p>
              </li>
            {/each}
          </ul>
        </div>
      </section>
      {/if}

      <div class="meeting-tools">
        <div class="tools-nav" role="group" aria-label={words.meetingPanel}>
          <button type="button" aria-pressed={tab === 'agenda'} onclick={() => { tab = 'agenda' }}>{words.meetingAgenda}</button>
          <button type="button" aria-pressed={tab === 'notes'} onclick={() => { tab = 'notes' }}>{words.meetingNotes}</button>
        </div>
        <div class="tools-content">
          {#if tab === 'agenda'}
            <section class="stack" aria-label={words.meetingAgenda}>
              {#if editing}
                <form class="stack" onsubmit={(event) => { event.preventDefault(); void update('agenda', {
                  agenda: editing?.map(({ title, minutes }) => ({ title, minutes })), save_series: series,
                }) }}>
                  {#if editing.length}
                    <div class="agenda-fields muted small"><span>{words.agendaItem}</span><span>{words.agendaLimitShort}</span></div>
                  {/if}
                  {#each editing as entry, index (index)}
                    <div class="agenda-fields">
                      <input aria-label={words.agendaItem} placeholder={words.agendaItem} bind:value={entry.title} maxlength="160" required />
                      <input aria-label={words.agendaMinutes} title={words.agendaMinutes} type="number" min="1" max="360" bind:value={entry.minutes} required />
                      <Button tone="icon" label={words.deleteItem} disabled={pending} onclick={() => { editing = editing?.filter((_, item) => item !== index) }}><X /></Button>
                    </div>
                  {/each}
                  <div class="row wrap">
                    <Button disabled={pending || editing.length >= 24} onclick={() => editing?.push({ title: '', minutes: 5 })}><Plus />{words.addAgendaItem}</Button>
                    {#if !editing.length}<Button disabled={pending} onclick={() => { editing = [
                      { title: words.dailyUpdates, minutes: 5 }, { title: words.dailyBlockers, minutes: 3 }, { title: words.dailyPlan, minutes: 2 },
                    ] }}>{words.dailyAgenda}</Button>{/if}
                  </div>
                  {#if panel.series}<label class="check"><input type="checkbox" bind:checked={series} />{words.saveAgendaSeries}</label>{/if}
                  <div class="row wrap">
                    <Button disabled={pending} type="submit" tone="primary">{words.saveAgenda}</Button>
                    <Button disabled={pending} onclick={() => { editing = undefined; series = false }}>{words.cancel}</Button>
                  </div>
                </form>
              {:else}
                {#if current}
                  <div class="agenda-current">
                    <strong>{current.title}</strong>
                    <span class="timer" class:over={itemElapsed >= current.minutes * 60}>{clockText(itemElapsed)} / {clockText(current.minutes * 60)}</span>
                  </div>
                  {#if next}
                    <div class="agenda-next"><span class="muted">{words.nextAgendaItem}</span><strong>{next.title}</strong></div>
                  {/if}
                {:else}<p class="muted">{words.meetingAgendaEmpty}</p>{/if}
                <div class="row wrap">
                  {#if next}<Button label={words.nextAgendaItem} disabled={pending} onclick={() => void update('next')}><MoveRight />{words.advanceAgenda}</Button>{/if}
                  <Button onclick={() => { editing = panel.agenda.map((item) => ({ ...item })) }}><Pencil />{words.editAgenda}</Button>
                </div>
              {/if}
            </section>
          {:else}
            <div class="stack notes">
              <MeetingTimeline entries={panel.entries} {words} showHeading={false} />
              <form class="stack" onsubmit={(event) => { event.preventDefault(); void update('note', { text: note }) }}>
                <label class="field">{words.meetingNote}<textarea rows="2" maxlength="4000" bind:value={note}></textarea></label>
                <div><Button type="submit" disabled={pending || !note.trim()}>{words.saveNote}</Button></div>
              </form>
            </div>
          {/if}
        </div>
      </div>
    </div>
  {/if}
</div>

<style>
  .meeting-panel { margin: 0 17px 10px; border: 1px solid var(--line); border-radius: 9px; background: var(--surface); }
  .bar, .recording-status { display: flex; align-items: center; min-width: 0; gap: 10px; }
  .bar { justify-content: space-between; gap: 8px 16px; padding: 8px 12px; flex-wrap: wrap; }
  .recording-status { flex: 1 1 260px; }
  .recording-title { display: grid; min-width: 0; gap: 1px; }
  .recording-title strong, .recording-title span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .recording-title span { color: var(--muted); font-size: 12px; }
  .live-dot { width: 8px; height: 8px; flex: none; border-radius: 50%; background: var(--danger); }
  .timer, .line-meta time { font-variant-numeric: tabular-nums; white-space: nowrap; }
  .recording-heading { min-width: 0; }
  .recording-heading .timer { color: var(--muted); font-size: 12px; }
  .controls { flex-wrap: wrap; }
  .problem { display: block; padding: 4px 12px 8px; color: var(--danger); }
  .body { display: grid; grid-template-columns: minmax(0, 1.5fr) minmax(245px, 1fr);
    grid-template-rows: minmax(0, auto); min-height: 148px; max-height: min(39vh, 345px);
    min-width: 0; border-top: 1px solid var(--line); }
  .transcript, .meeting-tools { display: flex; flex-direction: column; min-width: 0; min-height: 0; }
  .transcript h2 { padding: 11px 14px 5px; font-size: 14px; }
  .live-status { padding: 0 14px 5px; }
  .feed, .tools-content { flex: 1 1 auto; min-height: 0; overflow: auto; overscroll-behavior: contain; }
  .feed { padding: 0 14px 8px; }
  .feed ul { list-style: none; margin: 0; padding: 0; }
  .feed li { padding: 7px 0; overflow-wrap: anywhere; }
  .feed li + li { border-top: 1px solid var(--line); }
  .line-meta { display: flex; gap: 4px 10px; flex-wrap: wrap; font-size: 12px; color: var(--muted); }
  .draft-state { color: var(--accent); }
  .feed li p { margin-top: 2px; font-size: 14px; line-height: 1.45; }
  .draft p { color: var(--muted); }
  .meeting-tools { border-inline-start: 1px solid var(--line); }
  .tools-only { display: block; max-height: none; }
  .tools-only .meeting-tools { border-inline-start: 0; }
  .tools-nav { display: flex; flex-wrap: wrap; gap: 0 14px; padding: 0 12px; border-bottom: 1px solid var(--line); }
  .tools-nav button { min-height: 36px; padding: 0 0 1px; border: 0; border-bottom: 2px solid transparent;
    background: transparent; color: var(--muted); font-size: 12px; font-weight: 600; }
  .tools-nav button[aria-pressed="true"] { color: var(--ink); border-bottom-color: var(--accent); }
  .tools-nav button:hover { color: var(--ink); }
  .tools-content { padding: 10px 12px; }
  .agenda-current { display: flex; align-items: baseline; justify-content: space-between; gap: 6px 10px; flex-wrap: wrap; }
  .agenda-current .timer { color: var(--muted); font-size: 12px; }
  .agenda-current .over { color: var(--danger); }
  .agenda-next { display: grid; font-size: 12px; gap: 2px; }
  .agenda-fields { display: grid; grid-template-columns: minmax(0, 1fr) 64px auto; gap: 5px; align-items: center; }
  .agenda-fields input { min-width: 0; width: 100%; }
  @media (max-width: 720px) {
    .body { display: block; overflow: auto; }
    .feed { max-block-size: 170px; }
    .meeting-tools { border-inline-start: 0; border-top: 1px solid var(--line); }
    .tools-content { overflow: visible; }
    .bar .controls { gap: 5px; }
  }
</style>
