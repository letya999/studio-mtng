<script lang="ts">
  import { onDestroy } from 'svelte'
  import type { Desktop } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import Button from '../../shared/ui/Button.svelte'
  import { pcmRate, streamPcm } from '../../shared/streamPcm'
  import { PhraseBuffer } from './phraseBuffer'

  let { api, words, disabled = false }: { api: Desktop; words: Words; disabled?: boolean } = $props()
  let controller = $state<AbortController>()
  let level = $state<number>()
  let sample = $state.raw<Float32Array>()
  let problem = $state('')
  let playback = $state<AudioContext>()
  let destroyed = false

  async function closePlayback() {
    const context = playback
    playback = undefined
    if (context && context.state !== 'closed') await context.close()
  }

  async function start() {
    if (controller) return
    const run = new AbortController()
    controller = run
    level = undefined
    sample = undefined
    problem = ''
    let allowed = false
    try {
      await closePlayback()
      await api.pcmProbe(true)
      allowed = true
      if (run.signal.aborted) return
      const buffer = new PhraseBuffer()
      let phrase: Float32Array | undefined
      const result = await streamPcm(run.signal, (pcm) => {
        phrase = buffer.push(pcm) ?? phrase
        let peak = 0
        for (const value of pcm) peak = Math.max(peak, Math.abs(value))
        level = peak
      }, 10)
      if (destroyed || !result) return
      sample = buffer.finish() ?? phrase
      problem = result.interrupted ? words.pcmInterrupted : sample ? '' : words.pcmQuiet
    } catch (error) {
      if (!destroyed && !run.signal.aborted) problem = (error as Error).message
    } finally {
      if (allowed) await api.pcmProbe(false).catch(() => {})
      controller = undefined
    }
  }

  async function play() {
    if (!sample || playback) return
    const context = new AudioContext()
    playback = context
    try {
      const buffer = context.createBuffer(1, sample.length, pcmRate)
      buffer.getChannelData(0).set(sample)
      const source = context.createBufferSource()
      source.buffer = buffer
      source.connect(context.destination)
      source.onended = () => { if (playback === context) void closePlayback() }
      source.start()
      await context.resume()
    } catch (error) {
      if (!destroyed) problem = (error as Error).message
      await closePlayback()
    }
  }

  onDestroy(() => {
    destroyed = true
    controller?.abort()
    void closePlayback()
  })
</script>

<section class="settings-pcm-probe">
  <div><h2>{words.pcmProbe}</h2><p>{words.pcmProbeHint}</p></div>
  <div>
    <div class="row wrap">
      {#if controller}
        <Button onclick={() => controller?.abort()}>{words.pcmStop}</Button>
        {#if level !== undefined}
          <meter aria-label={words.pcmProbe} min="0" max="1" value={level}></meter>
        {/if}
        <span role="status">{level === undefined ? words.pcmOpening : words.pcmListening}</span>
      {:else}
        <Button {disabled} onclick={() => void start()}>{words.pcmStart}</Button>
        {#if sample}
          <Button disabled={!!playback} onclick={() => void play()}>{words.listen}</Button>
          <span role="status">{words.pcmSample}</span>
        {/if}
      {/if}
    </div>
    {#if problem}<p role="alert">{problem}</p>{/if}
  </div>
</section>

<style>
  h2 { margin: 0 0 6px; font-size: 16px; }
  p { margin: 0; color: var(--muted); }
  [role="alert"] { margin-top: 8px; }
</style>
