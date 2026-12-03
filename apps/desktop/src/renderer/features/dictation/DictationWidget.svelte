<script lang="ts">
  import { onMount, tick } from 'svelte'
  import { ArrowRight, ChevronDown, ChevronUp, Copy, GripHorizontal, Mic, Square, X } from '@lucide/svelte'
  import type { Desktop, DictationTarget, DictationUpdate } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import { pcmFrame, pcmRate, streamPcm } from '../../shared/streamPcm'
  import Button from '../../shared/ui/Button.svelte'

  let { api, words, autostart = false }: { api: Desktop; words: Words; autostart?: boolean } = $props()
  let confirmed = $state('')
  let draft = $state('')
  let note = $state('')
  const liveText = $derived(confirmed + draft)
  const text = $derived(append(note, liveText))
  let target = $state<DictationTarget>()
  let expanded = $state(false)
  const targetStatus = $derived(target === 'ready' ? words.dictationFieldReady
    : target === 'noField' ? words.dictationNoField : target === 'paused' ? words.dictationPaused
      : target === 'blocked' ? words.dictationBlocked : '')
  let model = $state('')
  let level = $state(0)
  let notice = $state('')
  let problem = $state('')
  type Capture = { kind: 'idle' }
    | { kind: 'loading' | 'opening' | 'listening' | 'stopping' | 'switching'; controller: AbortController }
  let capture = $state<Capture>({ kind: 'idle' })
  const active = $derived(capture.kind !== 'idle')
  const ending = $derived(capture.kind === 'stopping' || capture.kind === 'switching')
  const status = $derived(capture.kind === 'loading' ? words.dictationLoading
    : capture.kind === 'opening' ? words.pcmOpening
      : capture.kind === 'listening' ? words.dictationListening
        : ending ? words.dictationFinishing : notice)
  let editing = $state(false)
  let editor = $state<HTMLTextAreaElement>()
  let transcript = $state<HTMLDivElement>()
  let destroyed = false

  function append(previous: string, fresh: string) {
    return previous && fresh && !/\s$/.test(previous) ? previous + ' ' + fresh : previous + fresh
  }

  $effect(() => {
    if (text && transcript) {
      if (expanded) transcript.scrollTop = transcript.scrollHeight
      else transcript.scrollLeft = transcript.scrollWidth
    }
  })

  function update(value?: DictationUpdate) {
    if (!value || destroyed) return
    confirmed = value.confirmed
    draft = value.draft
    target = value.target
  }

  async function start() {
    if (capture.kind !== 'idle') return
    const controller = new AbortController()
    capture = { kind: 'loading', controller }
    editing = false
    confirmed = ''
    draft = ''
    model = ''
    level = 0
    problem = ''
    notice = ''
    let ready = false
    const batch = new Float32Array(8 * pcmFrame)
    let used = 0
    let backlog = 0
    let failed = false
    let pending = Promise.resolve()

    function flush() {
      if (!used || failed) return
      const packet = batch.slice(0, used)
      used = 0
      backlog += packet.length
      pending = pending.then(async () => {
        if (failed || destroyed) return
        update(await api.dictation('audio', packet))
      }).catch((error: Error) => {
        if (!destroyed) problem = error.message
        failed = true
        controller.abort()
      }).finally(() => { backlog -= packet.length })
    }

    try {
      const started = await api.dictation('start')
      model = started?.model ?? ''
      update(started)
      if (!model || destroyed) return
      ready = true
      if (!controller.signal.aborted) {
        capture = { kind: 'opening', controller }
        const result = await streamPcm(controller.signal, (frame) => {
          if (!controller.signal.aborted && capture.kind === 'opening') capture = { kind: 'listening', controller }
          let peak = 0
          for (const sample of frame) peak = Math.max(peak, Math.abs(sample))
          level = peak
          if (backlog > 4 * pcmRate) {
            if (!problem) void api.dictation('problem', 'cpuBacklog').catch(() => {})
            problem = words.dictationBusy
            stop()
          }
          batch.set(frame, used)
          used += frame.length
          if (used === batch.length) flush()
        }, 120)
        if (result?.interrupted && !problem) {
          void api.dictation('problem', 'captureInterrupted').catch(() => {})
          problem = words.pcmInterrupted
        }
      }
      if (destroyed) return
      if (!ending) capture = { kind: 'stopping', controller }
      flush()
      await pending
      if (destroyed || failed) return
      update(await api.dictation('finish'))
      ready = false
      notice = !liveText ? words.dictationEmpty
        : target === 'paused' || target === 'noField' ? words.dictationDraftSaved : ''
    } catch (error) {
      if (ready && !controller.signal.aborted && !destroyed && !ending) {
        void api.dictation('problem', 'microphone').catch(() => {})
      }
      if (!destroyed) problem = (error as Error).message
    } finally {
      if (ready && !destroyed) await api.dictation('cancel').catch(() => {})
      if (!destroyed) {
        const switching = capture.kind === 'switching'
        note = append(note, liveText)
        confirmed = draft = ''
        capture = { kind: 'idle' }
        if (target === 'paused' || target === 'blocked') target = undefined
        if (switching) void start()
      }
    }
  }

  function stop(kind: 'stopping' | 'switching' = 'stopping') {
    if (capture.kind === 'idle' || ending) return
    const { controller } = capture
    capture = { kind, controller }
    controller.abort()
  }

  function toggle() { if (capture.kind === 'idle') void start(); else stop() }

  function resize() {
    if (editing) void edit(false)
    expanded = !expanded
    void api.dictation('resize', expanded).catch((error: Error) => { problem = error.message })
  }

  async function copy() {
    try { await api.dictation('copy', text); notice = words.dictationCopied }
    catch (error) { problem = (error as Error).message }
  }

  async function edit(value: boolean) {
    if (active) return
    editing = value
    try {
      await api.dictation('edit', value)
      if (value && editing) {
        await tick()
        editor?.focus()
      }
    } catch (error) {
      editing = false
      problem = (error as Error).message
    }
  }

  function clear() {
    if (active) return
    note = notice = problem = ''
  }

  onMount(() => {
    const unsubscribe = api.onEvent(({ event }) => { if (event === 'dictationToggle') toggle() })
    let probing = false
    async function probe() {
      if (active || editing || probing) return
      probing = true
      try {
        const value = await api.dictation('target')
        if (!active && !editing && !destroyed && value) target = value.target
      } catch { /* Dictation can still run in preview mode. */ }
      finally { probing = false }
    }
    if (autostart) void start()
    else void probe()
    const timer = setInterval(() => void probe(), 850)
    return () => {
      destroyed = true
      if (capture.kind !== 'idle') capture.controller.abort()
      clearInterval(timer)
      unsubscribe()
    }
  })
</script>

<main class="widget" class:expanded>
  <header class="row spread">
    <div class="row grip" title={words.dictationDrag}>
      <GripHorizontal size={16} /><strong>{words.dictation}</strong>
    </div>
    <div class="row controls">
      {#if active}
        {#if target === 'paused' && !ending}
          <Button tone="icon" label={words.dictationContinueHere} onclick={() => stop('switching')}><ArrowRight size={14} /></Button>
        {/if}
        <Button tone="icon" label={words.stopRecording} disabled={ending} onclick={toggle}><Square size={14} /></Button>
      {:else}
        <Button tone="icon" label={words.dictation} onclick={toggle}><Mic size={14} /></Button>
        {#if text}<Button label={words.dictationCopy} tone="icon" onclick={() => void copy()}><Copy size={16} /></Button>{/if}
      {/if}
      <Button tone="icon" label={expanded ? words.dictationCollapse : words.dictationExpand} onclick={resize}>
        {#if expanded}<ChevronDown size={16} />{:else}<ChevronUp size={16} />{/if}
      </Button>
      <Button tone="icon" label={words.close} onclick={() => void api.dictation('close')}><X size={16} /></Button>
    </div>
  </header>
  {#if editing}
    <textarea bind:this={editor} bind:value={note} aria-label={words.dictationEdit} spellcheck="false"></textarea>
  {:else}
    <div class="transcript" bind:this={transcript} role="log" aria-label={words.dictation}>
      {text.slice(0, text.length - draft.length)}<span class="draft">{draft}</span>
    </div>
  {/if}
  <div class="hint" role="status" title={targetStatus || status}>
    {#if problem}<span role="alert" title={problem}>{problem}</span>
    {:else}{active && !ending && (target === 'paused' || target === 'blocked') ? targetStatus
      : editing ? words.dictationEditing
        : capture.kind === 'listening' && target === 'noField' ? words.dictationDraftOnly : status || targetStatus}{/if}
  </div>
  {#if expanded}
    <footer class="row spread small muted">
      {#if active}
        <span>{model}</span>
        {#if !ending}<meter aria-label={words.pcmProbe} min="0" max="1" value={level}></meter>{/if}
      {:else}
        <Button onclick={() => void edit(!editing)}>{editing ? words.dictationDone : words.dictationEdit}</Button>
        <Button onclick={clear} disabled={!note}>{words.dictationClear}</Button>
      {/if}
      {#if !model && problem}<Button onclick={() => void api.dictation('models')}>{words.models}</Button>{/if}
    </footer>
  {/if}
</main>

<style>
  .widget { box-sizing: border-box; height: 100vh; padding: 2px 6px; display: grid; grid-template-rows: 25px minmax(0, 1fr) 13px; gap: 1px; }
  .grip { -webkit-app-region: drag; flex: 1; align-self: stretch; cursor: move; user-select: none; white-space: nowrap; }
  .controls { -webkit-app-region: no-drag; gap: 1px; }
  .controls :global(button) { width: 24px; height: 24px; min-width: 24px; min-height: 24px; padding: 2px; }
  .transcript { min-height: 0; min-width: 0; overflow: hidden; white-space: pre; font-size: 12px; }
  .hint { font-size: 11px; color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .draft { color: var(--muted); }
  .expanded { padding: 10px 12px; grid-template-rows: 30px minmax(0, 1fr) auto auto; gap: 6px; }
  .expanded .transcript { overflow: auto; overflow-wrap: anywhere; white-space: pre-wrap; font-size: 16px; }
  .expanded .hint { white-space: normal; }
  textarea { min-height: 0; resize: none; padding: 6px; font: inherit; color: inherit; }
  meter { width: 86px; }
</style>
