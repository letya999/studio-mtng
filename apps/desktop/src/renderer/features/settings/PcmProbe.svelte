<script lang="ts">
  import { onDestroy } from 'svelte'
  import type { Desktop, WorkspaceApi } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import Button from '../../shared/ui/Button.svelte'
  import { streamPcm } from '../../shared/streamPcm'
  import { playAudioTest } from '../../shared/audioOutput'
  import { PhraseBuffer } from './phraseBuffer'

  let { api, words, disabled = false, input = '', output = '', dictionary = '', onDevices }: {
    api: Desktop | WorkspaceApi; dictionary?: string; words: Words; disabled?: boolean; input?: string; output?: string; onDevices?: () => void
  } = $props()
  let controller = $state<AbortController>()
  let level = $state<number>()
  let sample = $state.raw<Float32Array>()
  let problem = $state('')
  let playback = $state(false)
  let microphone = $state('')
  let destroyed = false
  let draft = $state('')
  async function transcribe() {
    if (!sample) return
    problem = ''
    playback = true
    try {
      const bytes = new Uint8Array(sample.buffer, sample.byteOffset, sample.byteLength)
      let binary = ''
      for (let i = 0; i < bytes.length; i += 8192) binary += String.fromCharCode(...bytes.subarray(i, i + 8192))
      draft = await api.call<string>('dictate', { pcm: btoa(binary), dictionary })
      if (!draft) problem = words.noSpeech
    } catch { problem = words.archiveNoSpeech }
    finally { playback = false }
  }

  async function start() {
    if (controller) return
    const run = new AbortController()
    controller = run
    level = undefined
    draft = ''
    sample = undefined
    problem = ''
    let allowed = false
    try {
      if ('pcmProbe' in api) {
        await api.pcmProbe(true)
        allowed = true
      }
      if (run.signal.aborted) return
      const buffer = new PhraseBuffer()
      let phrase: Float32Array | undefined
      const result = await streamPcm(run.signal, (pcm) => {
        phrase = buffer.push(pcm) ?? phrase
        let peak = 0
        for (const value of pcm) peak = Math.max(peak, Math.abs(value))
        level = peak
      }, 10, input, (track) => {
        if (!destroyed) { microphone = track.label; onDevices?.() }
      })
      if (destroyed || !result) return
      sample = buffer.finish() ?? phrase
      problem = result.interrupted ? words.pcmInterrupted : sample ? '' : words.pcmQuiet
    } catch (error) {
      if (!destroyed && !run.signal.aborted) problem = (error as Error).message
    } finally {
      if (allowed && 'pcmProbe' in api) await api.pcmProbe(false).catch(() => {})
      controller = undefined
    }
  }

  async function play() {
    if (!sample || playback) return
    playback = true
    try {
      await playAudioTest(output, sample)
    } catch (error) {
      if (!destroyed) problem = (error as Error).message
    } finally { playback = false }
  }

  onDestroy(() => {
    destroyed = true
    controller?.abort()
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
        <Button disabled={disabled || playback} onclick={() => void start()}>{words.pcmStart}</Button>
        {#if sample}
          <Button disabled={!!playback} onclick={() => void play()}>{words.listen}</Button>
          {#if !('pcmProbe' in api)}
            <Button disabled={playback} onclick={() => void transcribe()}>{words.webDictate}</Button>
          {/if}
          <span role="status">{words.pcmSample}</span>
        {/if}
      {/if}
    </div>
    {#if draft}<label class="field">{words.dictationDraftMode}<textarea rows="3" bind:value={draft}></textarea></label>{/if}
    {#if microphone}<p class="small">{words.audioCurrentInput} · {microphone}</p>{/if}
    {#if problem}<p role="alert">{problem}</p>{/if}
  </div>
</section>

<style>
  section { display: flex; gap: 10px 20px; flex-wrap: wrap; align-items: center; }
  h2 { margin: 0 0 3px; font-size: 15px; }
  p { margin: 0; color: var(--muted); font-size: 12px; }
  [role="alert"] { margin-top: 8px; }
</style>
