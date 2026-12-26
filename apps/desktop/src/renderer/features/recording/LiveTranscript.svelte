<script lang="ts">
  import { ChevronDown, PanelRightClose } from '@lucide/svelte'
  import type { LiveLine, LiveMeetingText } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import { clockText } from '../../shared/duration'
  import Button from '../../shared/ui/Button.svelte'

  let { live, elapsed, words, collapse }: {
    live?: LiveMeetingText; elapsed: number; words: Words; collapse: () => void
  } = $props()
  let feed = $state<HTMLDivElement>()
  let following = $state(true)
  let selected = $state<number>()
  const status = $derived(live?.state === 'lagging' ? words.meetingLiveLag
    : live?.state === 'warming' ? words.meetingLiveWarming
    : live?.state === 'disabled' ? words.meetingLiveDisabled
    : !live || live.state === 'unavailable' ? words.meetingLiveUnavailable
    : !live.lines.length ? words.meetingLiveWaiting : '')
  const end = $derived(Math.max(15, Math.ceil(elapsed / 15) * 15))
  const start = $derived(Math.max(0, end - 45))
  const marks = $derived(Array.from({ length: 1 + (end - start) / 15 }, (_, index) => start + index * 15))
  const range = $derived(end - start)
  const lines = $derived(live?.lines ?? [])
  const visible = $derived(lines.filter((line) => line.end > start && line.offset < end))
  const tracks = $derived([...new Set(visible.map((line) => line.track))])

  function label(line: LiveLine) {
    return `${clockText(line.offset)}–${clockText(Math.ceil(line.end))}`
  }
  function position(seconds: number) {
    return 100 * (Math.max(start, Math.min(end, seconds)) - start) / range
  }
  function locate(line: LiveLine) {
    following = false
    selected = line.id
    const row = feed?.querySelector<HTMLElement>(`[data-line="${line.id}"]`)
    row?.scrollIntoView({ block: 'nearest' })
    row?.focus({ preventScroll: true })
  }
  function returnToLive() {
    selected = undefined
    following = true
    if (feed) feed.scrollTop = feed.scrollHeight
  }

  $effect(() => {
    if (!lines.length || !feed || !following) return
    const area = feed
    const frame = requestAnimationFrame(() => { area.scrollTop = area.scrollHeight })
    return () => cancelAnimationFrame(frame)
  })
</script>

<section class="live-pane" aria-label={words.meetingLiveText}>
  <header class="row spread">
    <h2>{words.meetingLiveText}</h2>
    <div class="row">
      <small class="muted">{words.meetingRecordingTime}</small>
      <Button tone="icon" label={words.hideMeetingLive} expanded={true} onclick={collapse}><PanelRightClose /></Button>
    </div>
  </header>
  <div class="timeline">
    <div class="row spread ticks" aria-hidden="true">{#each marks as mark (mark)}<time>{clockText(mark)}</time>{/each}</div>
    <div class="axis" role="group" aria-label={words.meetingTimeline}>
      {#each marks.slice(1, -1) as mark (mark)}<i class="tick" style:left={position(mark) + '%'}></i>{/each}
      {#each tracks as track (track)}
        <div class="track">
          {#each visible.filter((line) => line.track === track) as line (line.id)}
            <button type="button" class="interval" class:draft={line.draft} class:interrupted={line.interrupted}
              style:left={position(line.offset) + '%'} style:width={position(line.end) - position(line.offset) + '%'}
              aria-label={label(line)} title={label(line)} aria-pressed={selected === line.id} onclick={() => locate(line)}></button>
          {/each}
        </div>
      {/each}
      <i class="now" style:left={position(elapsed) + '%'} aria-hidden="true"></i>
    </div>
    <div class="row legend">
      <span class="row"><i></i>{words.meetingRecognized}</span>
      <span class="row"><i class="draft"></i>{words.liveDraft}</span>
      {#if status}<span role="status">{status}</span>{/if}
    </div>
  </div>
  <div class="feed" bind:this={feed} onscroll={(event) => {
    const area = event.currentTarget
    if (selected === undefined) following = area.scrollHeight - area.clientHeight - area.scrollTop < 24
  }}>
    {#each lines as line (line.id)}
      <article tabindex="-1" data-line={line.id} class:draft={line.draft} class:chosen={selected === line.id}>
        <div class="row meta">
          <time>{label(line)}</time>
          <span>{line.track === 'microphone' ? words.liveMicrophone : words.liveCallAudio}</span>
          {#if line.interrupted}<span>{words.meetingLiveInterrupted}</span>{/if}
        </div>
        <p class:muted={line.draft && !line.tail}>{line.tail ? line.text.slice(0, -line.tail.length) : line.text}{#if line.tail}
          <span class="muted">{line.tail}</span>{/if}</p>
      </article>
    {/each}
  </div>
  <footer>
    <button class="text-link row" type="button" onclick={returnToLive}><ChevronDown size={14} />{words.meetingBackToLive}</button>
  </footer>
</section>

<style>
  .live-pane { display: grid; grid-template-rows: auto auto minmax(0, 1fr) auto; width: 100%; height: 100%; min-width: 0; min-height: 0; }
  header { min-height: 50px; padding: 8px 8px 8px 16px; }
  header h2 { font-size: 16px; }
  header :global(button) { min-height: 29px; }
  .timeline { padding: 0 16px 6px; }
  .ticks, .legend, .meta { color: var(--muted); font-size: 11px; }
  .ticks { margin-bottom: 4px; }
  .axis { position: relative; display: flex; flex-direction: column; justify-content: center; min-height: 24px;
    border: 1px solid var(--line-strong); border-radius: 5px; background: var(--soft); }
  .track { position: relative; min-height: 11px; margin: 2px 0; }
  .tick, .now { position: absolute; width: 1px; pointer-events: none; top: 0; bottom: 0; background: var(--line-strong); }
  .now { top: -2px; bottom: -2px; background: var(--ink); }
  .interval, .legend i { background: color-mix(in srgb, var(--accent) 70%, var(--surface)); border-radius: 2px; }
  .interval { position: absolute; top: 0; height: 100%; min-width: 4px; padding: 0; border: 0; }
  .interval:hover, .interval[aria-pressed=true] { background: var(--accent); }
  .interval.draft, .legend .draft { background: repeating-linear-gradient(135deg, var(--accent-soft) 0 3px, var(--accent) 3px 4px, var(--accent-soft) 4px 7px); }
  .interval.interrupted { background: var(--line-strong); }
  .legend { gap: 4px 12px; flex-wrap: wrap; min-height: 22px; }
  .legend .row { gap: 5px; }
  .legend i { display: inline-block; width: 12px; height: 7px; }
  .feed { padding: 0 16px; overflow: auto; min-width: 0; overscroll-behavior: contain; scrollbar-width: thin; }
  article { padding: 6px 2px; border-top: 1px solid var(--line); overflow-wrap: anywhere; }
  article.chosen { background: var(--accent-soft); }
  article p { margin-top: 2px; font-size: 13px; line-height: 1.42; }
  .meta { flex-wrap: wrap; gap: 3px 8px; }
  .meta time { color: var(--accent); }
  footer { min-height: 33px; display: flex; align-items: center; border-top: 1px solid var(--line); padding: 0 26px 0 12px; font-size: 12px; }
</style>
