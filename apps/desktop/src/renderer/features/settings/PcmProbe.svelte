<script lang="ts">
  import { BrowserJournal } from '../../shared/browserJournal.svelte'
  import { getContext, onDestroy, onMount } from 'svelte'
  import type { Desktop, WorkspaceApi } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import Button from '../../shared/ui/Button.svelte'
  import { streamPcm, pcmRate } from '../../shared/streamPcm'
  import { playAudioTest } from '../../shared/audioOutput'
  import { PhraseBuffer } from './phraseBuffer'

  let { api, words, disabled = false, input = '', output = '', dictionary = '', onDevices,
    shortcut, hold, signal, autoCopy = false, quick = false, probing = $bindable(false) }: {
    autoCopy?: boolean; quick?: boolean; shortcut?: string; hold?: boolean; signal?: boolean; probing?: boolean
    api: Desktop | WorkspaceApi; dictionary?: string; words: Words; disabled?: boolean; input?: string; output?: string; onDevices?: () => void
  } = $props()
  const journal = getContext<BrowserJournal | undefined>(BrowserJournal)
  let controller = $state<AbortController>()
  let level = $state<number>()
  let sample = $state.raw<Float32Array>()
  let problem = $state('')
  let playback = $state(false)
  let microphone = $state('')
  let destroyed = false
  let draft = $state('')
  let copied = $state(false)
  let quiet = $state(false)
  let elapsed = $state(0)
  let held = ''
  const db = $derived(Math.round(20 * Math.log10(Math.max(0.0001, level ?? 0))))

  function down(event: KeyboardEvent) {
    if (!shortcut || event.key !== shortcut || event.repeat || event.altKey || event.ctrlKey || event.metaKey ||
        event.shiftKey || event.defaultPrevented || disabled || playback || document.querySelector('dialog[open]')) return
    event.preventDefault()
    if (controller) {
      if (!hold) controller.abort()
    } else {
      held = hold ? shortcut : ''
      void start()
    }
  }
  function release() {
    if (held) controller?.abort()
    held = ''
  }
  async function copy() {
    try { await navigator.clipboard.writeText(draft); copied = true }
    catch { problem = words.copyDraftHint }
  }

  async function transcribe() {
    if (!sample) return
    problem = ''
    playback = true
    copied = false
    try {
      const bytes = new Uint8Array(sample.buffer, sample.byteOffset, sample.byteLength)
      let binary = ''
      for (let i = 0; i < bytes.length; i += 8192) binary += String.fromCharCode(...bytes.subarray(i, i + 8192))
      draft = await api.call<string>('dictate', { pcm: btoa(binary), dictionary })
      if (!draft) problem = words.noSpeech
      else if (autoCopy && !destroyed) await copy()
    } catch { problem = words.archiveFailed }
    finally { playback = false }
  }

  async function start() {
    if (controller || playback || disabled) return
    probing = true
    copied = false
    elapsed = 0
    microphone = ''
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
      let frames = 0
      const result = await streamPcm(run.signal, (pcm) => {
        if (!frames && signal) void playAudioTest(output).catch(() => { problem = words.audioOutputFailed })
        frames += pcm.length
        elapsed = Math.floor(frames / pcmRate)
        level = Math.max(buffer.push(pcm), (level ?? 0) * 0.86)
      }, 10, input, (track) => {
        if (!destroyed) { microphone = track.label; onDevices?.() }
      })
      if (destroyed || !result) return
      sample = buffer.finish()
      quiet = buffer.quiet
      journal?.write('microphone.test', { durationMs: Math.round(frames * 1000 / pcmRate), quiet,
        interrupted: result.interrupted, signal: !!sample }, result.interrupted || !sample)
      if (result.interrupted) problem = words.pcmInterrupted
      else if (!sample) problem = /vb-audio|cable output/i.test(microphone) ? words.pcmCable : words.pcmQuiet
    } catch (error) {
      if (!destroyed && !run.signal.aborted) {
        const name = (error as Error).name
        problem = name === 'NotAllowedError' ? words.pcmPermission
          : ['OverconstrainedError', 'NotFoundError', 'NotReadableError'].includes(name) ? words.pcmUnavailable
          : words.pcmInterrupted
        journal?.write('microphone.test', { reason: name === 'NotAllowedError' ? 'permission' : 'unavailable' }, true)
        onDevices?.()
      }
    } finally {
      if (allowed && 'pcmProbe' in api) await api.pcmProbe(false).catch(() => {})
      controller = undefined
      probing = false
      held = ''
    }
  }

  async function play() {
    if (!sample || playback) return
    playback = true
    probing = true
    problem = ''
    try {
      await playAudioTest(output, sample)
    } catch {
      if (!destroyed) problem = words.audioOutputFailed
    } finally { playback = false; probing = false }
  }

  $effect(() => { if (disabled) controller?.abort() })

  onMount(() => { if (quick) void start() })
  onDestroy(() => {
    destroyed = true
    controller?.abort()
  })
</script>

<svelte:window onkeydown={down} onkeyup={event => { if (event.key === held) release() }} onblur={release} />

<section class="settings-pcm-probe">
  <div>{#if !quick}<h2>{words.pcmProbe}</h2>{/if}<p>{quick ? words.quickDictationHint : words.pcmProbeHint}</p></div>
  <div>
    <div class="row wrap">
      {#if controller}
        <Button onclick={() => controller?.abort()}>{quick ? words.stopRecording : words.pcmStop}</Button>
        {#if level !== undefined}
          <meter aria-label={words.pcmProbe} min="-80" max="0" value={db}></meter>
          <span class="small mono">{elapsed} / 10 · {db <= -80 ? '—' : db + ' dB'}</span>
        {/if}
        <span role="status">{level === undefined ? words.pcmOpening : quick ? words.dictationListening : words.pcmListening}</span>
      {:else}
        <Button disabled={disabled || playback} onclick={() => void start()}>{quick ? words.startDictation : words.pcmStart}</Button>
        {#if sample}
          <Button disabled={disabled || playback} onclick={() => void play()}>{words.listen}</Button>
          {#if !('pcmProbe' in api)}
            <Button disabled={disabled || playback} onclick={() => void transcribe()}>{words.webDictate}</Button>
          {/if}
          <span role="status">{words.pcmSample}</span>
        {/if}
      {/if}
    </div>
    {#if sample && quiet}<p>{words.pcmLow}</p>{/if}
    {#if draft}
      <label class="field">{autoCopy ? words.dictation : words.dictationDraftMode}<textarea rows="3" bind:value={draft} oninput={() => copied = false}></textarea></label>
      <Button onclick={() => void copy()}>{copied ? words.copied : words.dictationCopy}</Button>
    {/if}
    {#if microphone}<p class="small">{words.audioCurrentInput} · {microphone}</p>{/if}
    {#if problem}<p role="alert">{problem}</p>{/if}
  </div>
</section>

<style>
  section { display: flex; gap: 10px 20px; flex-wrap: wrap; align-items: center; }
  section > div { min-width: 0; overflow-wrap: anywhere; }
  section > div:last-child { display: grid; gap: 8px; flex: 1 1 310px; }
  meter { width: 120px; accent-color: var(--accent); }
  h2 { margin: 0 0 3px; font-size: 15px; }
  p { margin: 0; color: var(--muted); font-size: 12px; }
  [role="alert"] { margin-top: 8px; color: var(--danger); }
</style>
