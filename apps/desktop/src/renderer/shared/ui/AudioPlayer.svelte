<script lang="ts">
  import { Pause, Play } from '@lucide/svelte'
  import type { Words } from '../../../shared/i18n'
  import { clockText } from '../duration'
  import Button from './Button.svelte'

  let { src, words, player = $bindable(), onError, onTime }: {
    src: string; words: Words; player?: HTMLAudioElement
    onError: () => void; onTime?: () => void
  } = $props()
  let position = $state(0)
  let duration = $state(0)
  let playing = $state(false)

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

<div class="audio-player" data-log="audio-player">
  <audio bind:this={player} {src} preload="metadata" onerror={onError} onloadedmetadata={update}
    ondurationchange={update} ontimeupdate={update} onseeked={update}
    onplay={update} onpause={update} onended={update}></audio>
  <Button tone="icon" label={playing ? words.pauseAudio : words.playAudio}
    disabled={!duration} onclick={toggle}>
    {#if playing}<Pause />{:else}<Play />{/if}
  </Button>
  <div class="audio-position">
    <input type="range" min="0" max={duration} step="0.01" value={position} disabled={!duration}
      aria-label={words.seekAudio} aria-valuetext={clockText(position) + ' / ' + clockText(duration)}
      oninput={(event) => {
        if (player) player.currentTime = event.currentTarget.valueAsNumber
      }} />
    <div class="row spread audio-time mono">
      <span>{clockText(position)} / {clockText(duration)}</span>
      <span>{words.remaining} {clockText(Math.ceil(duration - position))}</span>
    </div>
  </div>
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
</style>
