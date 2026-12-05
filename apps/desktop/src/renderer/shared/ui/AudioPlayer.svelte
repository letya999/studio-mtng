<script lang="ts">
  import { Pause, Play } from '@lucide/svelte'
  import { getContext } from 'svelte'
  import type { Words } from '../../../shared/i18n'
  import { clockText } from '../duration'
  import Button from './Button.svelte'
  import { audioOutput } from '../audioOutput'

  let { src, words, player = $bindable(), onError, onTime, onSeek, compact = false, range }: {
    src: string; words: Words; player?: HTMLAudioElement
    onError: () => void; onTime?: () => void
    onSeek?: () => void; compact?: boolean; range?: { start: number; end: number }
  } = $props()
  let position = $state(0)
  let duration = $state(0)
  let playing = $state(false)
  const output = getContext<(() => string) | undefined>(audioOutput)
  $effect(() => {
    const element = player
    const device = output?.() ?? ''
    if (element?.setSinkId && element.sinkId !== device) {
      void element.setSinkId(device).catch(() => { void element.setSinkId('').catch(() => {}) })
    }
  })

  function update() {
    if (!player) return
    duration = Number.isFinite(player.duration) ? player.duration : 0
    position = player.currentTime
    playing = !player.paused && !player.ended
    onTime?.()
  }

  function toggle() {
    if (!player) return
    if (player.paused) void player.play().catch(onError)
    else player.pause()
  }
</script>

<div class="audio-player" class:compact data-log="audio-player">
  <audio bind:this={player} {src} preload="metadata" onerror={onError} onloadedmetadata={update}
    ondurationchange={update} ontimeupdate={update} onseeked={update}
    onplay={update} onpause={update} onended={update}></audio>
  <Button tone="icon" label={playing ? words.pauseAudio : words.playAudio}
    disabled={!duration} onclick={toggle}>
    {#if playing}<Pause />{:else}<Play />{/if}
  </Button>
  {#if compact}<span class="mono compact-time">{clockText(position)}</span>{/if}
  <div class="audio-position">
    {#if compact && range && duration}
      <span class="clip" aria-hidden="true" style:left={(range.start / duration * 100) + '%'}
        style:width={(Math.max(0, Math.min(duration, range.end) - range.start) / duration * 100) + '%'}></span>
    {/if}
    <input type="range" min="0" max={duration} step="0.01" value={position} disabled={!duration}
      aria-label={words.seekAudio} aria-valuetext={clockText(position) + ' / ' + clockText(duration)}
      oninput={(event) => {
        onSeek?.()
        if (player) player.currentTime = event.currentTarget.valueAsNumber
      }} />
    {#if !compact}<div class="row spread audio-time mono">
      <span>{clockText(position)} / {clockText(duration)}</span>
      <span>{words.remaining} {clockText(Math.ceil(duration - position))}</span>
    </div>{/if}
  </div>
  {#if compact}<span class="mono compact-time">{clockText(duration)}</span>{/if}
</div>

<style>
  .audio-player {
    display: grid; grid-template-columns: auto minmax(0, 1fr); align-items: center;
    gap: 10px; padding: 8px 10px; margin: 8px 0; border: 1px solid var(--line);
    border-radius: 8px; background: var(--surface);
  }
  audio { display: none; }
  .audio-position { min-width: 0; }
  .audio-position input { width: 100%; accent-color: var(--accent); margin: 0; }
  .audio-time { font-size: 11px; gap: 8px; flex-wrap: wrap; }
  .compact { grid-template-columns: auto auto minmax(0, 1fr) auto; padding: 5px 9px; }
  .compact .audio-position { position: relative; display: flex; }
  .compact-time { font-size: 11px; }
  .clip { pointer-events: none; position: absolute; height: 5px; min-width: 2px; top: 50%; border-radius: 3px;
    transform: translateY(-50%); background: var(--accent); }
</style>
