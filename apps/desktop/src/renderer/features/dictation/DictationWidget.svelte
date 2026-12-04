<script lang="ts">
  import { onMount, tick } from 'svelte'
  import { ArrowRight, ChevronDown, ChevronUp, Copy, GripHorizontal, Mic, Square, X } from '@lucide/svelte'
  import type { Desktop, DictationSize, DictationTarget, DictationUpdate } from '../../../shared/contracts'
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
  let size = $state<DictationSize>('button')
  let hiding = $state(false)
  let dragging = $state(false)
  let dragOrigin: { id: number; x: number; y: number } | undefined
  let dragged = false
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
  const hint = $derived(active && !ending && (target === 'paused' || target === 'blocked') ? targetStatus
    : editing ? words.dictationEditing
      : capture.kind === 'listening' && target === 'noField' ? words.dictationDraftOnly : status || targetStatus)
  let finishTimer: ReturnType<typeof setTimeout> | undefined

  function append(previous: string, fresh: string) {
    return previous && fresh && !/\s$/.test(previous) ? previous + ' ' + fresh : previous + fresh
  }

  $effect(() => {
    if (size !== 'button' && text && transcript) transcript.scrollTop = transcript.scrollHeight
  })

  function update(value?: DictationUpdate) {
    if (!value || destroyed) return
    confirmed = value.confirmed
    draft = value.draft
    target = value.target
  }

  function keepDraft() {
    clearTimeout(finishTimer)
    note = append(note, liveText)
    confirmed = draft = ''
    capture = { kind: 'idle' }
    if (target === 'paused' || target === 'blocked') target = undefined
  }

  function cancelCapture() {
    if (capture.kind === 'idle') return
    capture.controller.abort()
    keepDraft()
    void api.dictation('cancel').catch(() => {})
  }

  async function start() {
    if (hiding || capture.kind !== 'idle') return
    const controller = new AbortController()
    capture = { kind: 'loading', controller }
    editing = false
    confirmed = ''
    draft = ''
    model = ''
    level = 0
    problem = ''
    notice = ''
    target = undefined
    const current = () => !destroyed && capture.kind !== 'idle' && capture.controller === controller
    const showLoading = setTimeout(() => {
      if (current() && capture.kind === 'loading' && size === 'button') void resize('medium')
    }, 400)
    const batch = new Float32Array(8 * pcmFrame)
    let used = 0
    let backlog = 0
    let pending = Promise.resolve()

    function fail(error: Error) {
      if (!current()) return
      problem = error.message
      cancelCapture()
      if (size === 'button') void resize('medium')
    }

    function flush() {
      if (!used || !current()) return
      const packet = batch.slice(0, used)
      used = 0
      backlog += packet.length
      pending = pending.then(async () => {
        if (!current()) return
        const value = await api.dictation('audio', packet)
        if (current()) update(value)
      }).catch(fail).finally(() => { backlog -= packet.length })
    }

    try {
      const started = await api.dictation('start')
      if (!current()) return
      if (!started?.model) throw new Error(words.pcmInterrupted)
      model = started.model
      update(started)
      capture = { kind: 'opening', controller }
      const result = await streamPcm(controller.signal, (frame) => {
        if (!current()) return
        if (capture.kind === 'opening') capture = { kind: 'listening', controller }
        if (backlog + used + frame.length > pcmRate) {
          void api.dictation('problem', 'cpuBacklog').catch(() => {})
          fail(new Error(words.dictationBusy))
          return
        }
        let peak = 0
        for (const sample of frame) peak = Math.max(peak, Math.abs(sample))
        level = peak
        batch.set(frame, used)
        used += frame.length
        if (used === batch.length) flush()
      }, 120)
      if (!current()) return
      if (result?.interrupted) {
        void api.dictation('problem', 'captureInterrupted').catch(() => {})
        problem = words.pcmInterrupted
      }
      if (!ending) stop()
      flush()
      await pending
      if (!current()) return
      const finished = await api.dictation('finish')
      if (!current()) return
      update(finished)
      notice = !liveText ? words.dictationEmpty
        : target === 'paused' || target === 'noField' ? words.dictationDraftSaved : ''
      const switching = capture.kind === 'switching'
      keepDraft()
      if (switching) void start()
    } catch (error) {
      if (current() && capture.kind === 'opening') {
        void api.dictation('problem', 'microphone').catch(() => {})
      }
      fail(error as Error)
    } finally {
      clearTimeout(showLoading)
    }
  }

  function stop(kind: 'stopping' | 'switching' = 'stopping') {
    if (capture.kind === 'idle') return
    if (capture.kind !== 'listening') {
      cancelCapture()
      return
    }
    const { controller } = capture
    capture = { kind, controller }
    void api.dictation('stopDelivery').catch(() => {})
    controller.abort()
    finishTimer = setTimeout(() => {
      void api.dictation('problem', 'finishTimeout').catch(() => {})
      problem = words.dictationBusy
      cancelCapture()
      if (kind === 'switching') void start()
    }, 650)
  }

  function toggle() {
    if (hiding) return
    if (capture.kind === 'idle') void start()
    else stop()
  }

  function endDrag(event?: PointerEvent) {
    if (!dragOrigin || (event && event.pointerId !== dragOrigin.id)) return
    dragOrigin = undefined
    dragging = false
    void api.dictation('drag', 'stop').catch(() => {})
  }

  const dragHandlers = {
    onpointerdown(event: PointerEvent) {
      if (event.button !== 0 || !event.isPrimary || dragOrigin) return
      const handle = event.currentTarget as HTMLElement
      handle.setPointerCapture(event.pointerId)
      dragOrigin = { id: event.pointerId, x: event.screenX, y: event.screenY }
      dragged = false
      void api.dictation('drag', 'start').catch(() => endDrag())
    },
    onpointermove(event: PointerEvent) {
      if (!dragOrigin || event.pointerId !== dragOrigin.id || dragging) return
      if (Math.hypot(event.screenX - dragOrigin.x, event.screenY - dragOrigin.y) < 4) return
      dragging = dragged = true
    },
    onpointerup: endDrag,
    onpointercancel: endDrag,
    onlostpointercapture: endDrag,
  }

  async function resize(next: DictationSize) {
    endDrag()
    if (editing) await edit(false)
    try {
      await api.dictation('resize', next)
      size = next
    } catch (error) { problem = (error as Error).message }
  }

  async function hideWidget() {
    try {
      await api.dictation('close')
      editing = false
      await resize('button')
    } catch (error) { problem = (error as Error).message }
    finally { hiding = false }
  }

  function close() {
    if (hiding) return
    hiding = true
    cancelCapture()
    void hideWidget()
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
      endDrag()
      if (capture.kind !== 'idle') capture.controller.abort()
      clearTimeout(finishTimer)
      clearInterval(timer)
      unsubscribe()
    }
  })
</script>

{#snippet microphone()}
  <button class="microphone" class:active class:problem={Boolean(problem)}
    type="button" aria-label={active ? words.stopRecording : words.dictation}
    aria-pressed={active} title={problem || hint || words.dictation}
    disabled={hiding} {...(size === 'button' ? dragHandlers : {})}
    onclick={(event) => { if (size !== 'button' || !event.detail || !dragged) toggle() }}>
    {#if active}<Square />{:else}<Mic />{/if}
  </button>
{/snippet}

<main class="widget" data-size={size} class:dragging class:compact={size === 'button'} class:expanded={size === 'large'}>
  {#if size === 'button'}
    <div class="row compact-tools">
      <div class="grip" title={words.dictationDrag} {...dragHandlers}><GripHorizontal size={14} /></div>
      <Button tone="icon" label={words.dictationExpand} onclick={() => void resize('medium')}><ChevronUp /></Button>
      <Button tone="icon" label={words.close} onclick={close}><X /></Button>
    </div>
    {@render microphone()}
  {:else}
    <header class="row spread">
      <div class="row grip" title={words.dictationDrag} {...dragHandlers}><GripHorizontal /><strong>{words.dictation}</strong></div>
      <div class="row controls">
        {#if active && target === 'paused' && !ending}
          <Button tone="icon" label={words.dictationContinueHere} onclick={() => stop('switching')}><ArrowRight /></Button>
        {/if}
        {@render microphone()}
        {#if size === 'large' && text}
          <Button tone="icon" label={words.dictationCopy} onclick={() => void copy()}><Copy /></Button>
        {/if}
        <Button tone="icon" label={words.dictationCollapse}
          onclick={() => void resize(size === 'large' ? 'medium' : 'button')}><ChevronDown /></Button>
        {#if size === 'medium'}
          <Button tone="icon" label={words.dictationExpand} onclick={() => void resize('large')}><ChevronUp /></Button>
        {/if}
        <Button tone="icon" label={words.close} onclick={close}><X /></Button>
      </div>
    </header>
    {#if editing}
      <textarea bind:this={editor} bind:value={note} aria-label={words.dictationEdit} spellcheck="false"></textarea>
    {:else}
      <div class="transcript" bind:this={transcript} role="log" aria-label={words.dictation}>
        {text.slice(0, text.length - draft.length)}<span class="draft">{draft}</span>
      </div>
    {/if}
  {/if}
  <div class="hint" class:screen-reader={size === 'button'} role="status" title={problem || hint}>
    {#if problem}<span role="alert">{problem}</span>{:else}{hint}{/if}
  </div>
  {#if size === 'large'}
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
  .widget { height: 100vh; padding: 6px 9px; display: grid; grid-template-rows: 28px minmax(0, 1fr) 15px; gap: 4px; background: var(--surface); border: 1px solid var(--line-strong); border-radius: 12px; }
  .grip { flex: 1; align-self: stretch; cursor: grab; touch-action: none; user-select: none; white-space: nowrap; min-width: 16px; }
  .dragging .grip, .compact.dragging .microphone { cursor: grabbing; }
  .controls { gap: 1px; }
  .controls :global(button) { width: 27px; height: 27px; min-width: 27px; min-height: 27px; padding: 3px; }
  .microphone { display: grid; place-items: center; padding: 0; border: 1px solid transparent; border-radius: 7px; background: transparent; }
  .microphone:hover { background: var(--hover); }
  .microphone.active { color: var(--danger); background: color-mix(in srgb, var(--danger) 13%, var(--surface)); }
  .microphone.problem { color: var(--danger); }
  .transcript { min-height: 0; min-width: 0; overflow: hidden; overflow-wrap: anywhere; white-space: pre-wrap; font-size: 13px; }
  .hint { font-size: 11px; color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .draft { color: var(--muted); }
  .expanded { padding: 10px 12px; grid-template-rows: 30px minmax(0, 1fr) minmax(15px, auto) auto; gap: 6px; }
  .expanded .transcript { overflow: auto; overflow-wrap: anywhere; white-space: pre-wrap; font-size: 16px; }
  .expanded .hint { white-space: normal; }
  textarea { min-height: 0; resize: none; padding: 6px; font: inherit; color: inherit; }
  meter { width: 86px; }
  .compact { position: relative; padding: 0 0 4px; border: 0; background: transparent; place-items: end center; grid-template-rows: 1fr; }
  .compact .microphone { width: 44px; height: 44px; border-radius: 50%; border-color: var(--line-strong); background: var(--surface); touch-action: none; }
  .compact .microphone:hover { background: var(--hover); }
  .compact .microphone.active { border-color: var(--danger); background: color-mix(in srgb, var(--danger) 13%, var(--surface)); }
  .compact-tools { position: absolute; top: 1px; left: 6px; right: 6px; height: 25px; gap: 1px; padding: 0 3px; background: var(--surface); border: 1px solid var(--line); border-radius: 8px; visibility: hidden; }
  .compact:hover .compact-tools, .compact:has(:focus-visible) .compact-tools, .compact.dragging .compact-tools { visibility: visible; }
  .compact-tools .grip { display: grid; place-items: center; }
  .compact-tools :global(button) { width: 23px; min-width: 23px; height: 23px; min-height: 23px; }
  .screen-reader { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
</style>
