<script lang="ts">
  import { onMount } from 'svelte'
  import { Bookmark, Captions, ChevronDown, Circle, GripHorizontal, GripVertical, PanelLeftOpen, PanelRightOpen, Pause, Play, Square, X } from '@lucide/svelte'
  import type { Desktop, MeetingPanel as PanelData, MeetingWidgetState } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import { calendarMarkdown } from '../../shared/markdown'
  import { clockText } from '../../shared/duration'
  import { widgetGesture } from '../../shared/widgetGesture'
  import Button from '../../shared/ui/Button.svelte'
  import FloatingWidgetButton from '../../shared/ui/FloatingWidgetButton.svelte'
  import AgendaDocument from './AgendaDocument.svelte'
  import LiveTranscript from './LiveTranscript.svelte'
  import MeetingPanel from './MeetingPanel.svelte'

  let { api, words }: { api: Pick<Desktop, 'meetingWidget' | 'openLink'>; words: Words } = $props()
  let session = $state<MeetingWidgetState>()
  let panel = $state<PanelData>()
  let initial = $state('')
  let expanded = $state(false)
  let visible = $state(false)
  let leftClosed = $state(false)
  let rightClosed = $state(false)
  let tools = $state(false)
  let dragging = $state(false)
  let fraction = $state(51)
  let issue = $state('')
  let pending = $state<'start' | 'stop' | 'pause' | 'resume'>()
  let agendaIssue = $state(false)
  let body = $state<HTMLDivElement>()
  const drag = widgetGesture((phase) => api.meetingWidget({ action: 'gesture', gesture: 'move', phase }),
    (active) => { dragging = active })
  const resize = widgetGesture((phase) => api.meetingWidget({ action: 'gesture', gesture: 'resize', phase }))
  const columns = $derived(leftClosed ? '36px 0px minmax(0, 1fr)' : rightClosed ? 'minmax(0, 1fr) 0px 36px'
    : `minmax(0, ${fraction}fr) 9px minmax(0, ${100 - fraction}fr)`)

  async function loadAgenda(id: string) {
    try {
      agendaIssue = false
      const next = await api.meetingWidget<PanelData>({ action: 'agenda' })
      if (session?.id !== id || next.id !== id) return
      initial = next.markdown ?? calendarMarkdown(next.description ?? '', next.description_html ?? '')
      panel = next
    } catch { if (session?.id === id) agendaIssue = true }
  }

  onMount(() => {
    let mounted = true
    let running = false
    async function refresh() {
      if (running || !mounted) return
      running = true
      try {
        const next = await api.meetingWidget<MeetingWidgetState | undefined>({ action: 'state' })
        if (!mounted || !next) return
        update(next)
      } catch { /* The next refresh can reconnect to the window. */ }
      finally { running = false }
    }
    void refresh()
    const timer = setInterval(() => void refresh(), 500)
    return () => {
      mounted = false
      clearInterval(timer)
      drag.end()
      resize.end()
    }
  })

  function update(next: MeetingWidgetState) {
    const changed = session?.id !== next.id
    session = next
    visible = next.visible
    expanded = next.expanded
    if (!next.active) tools = false
    if (changed) {
      leftClosed = rightClosed = tools = false
      panel = undefined
      initial = ''
      if (next.id) void loadAgenda(next.id)
    }
  }

  async function record(action: 'start' | 'stop' | 'pause' | 'resume') {
    const id = session?.id ?? ''
    if (pending || (action !== 'start' && !id)) return
    pending = action
    issue = ''
    try {
      const next = await api.meetingWidget<MeetingWidgetState>(action === 'start'
        ? { action } : { action, id })
      update(next)
    } catch (error) {
      issue = error instanceof Error ? error.message : String(error)
    } finally {
      pending = undefined
    }
  }

  function size(next: boolean) {
    drag.end()
    void api.meetingWidget({ action: 'expand', expanded: next }).then(() => { expanded = next }).catch(() => {})
  }
  function collapse(pane: 'agenda' | 'live') {
    if ((pane === 'agenda' && rightClosed) || (pane === 'live' && leftClosed)) {
      leftClosed = rightClosed = false
      size(false)
    } else if (pane === 'agenda') leftClosed = true
    else rightClosed = true
  }
  function close() {
    drag.end()
    resize.end()
    void api.meetingWidget({ action: 'hide' }).then(() => { visible = false }).catch(() => {})
  }
  function openLink(url: string) {
    void api.openLink(url).catch(() => { issue = words.meetingLinkError })
  }

  async function annotate(kind: 'mark' | 'note' | 'agenda' | 'next', fields?: Record<string, unknown>) {
    const id = session?.id
    if (!id) return
    const saved = await api.meetingWidget<PanelData | undefined>({ action: 'annotate', id, kind, fields })
    if (saved && session?.id === saved.id) panel = saved
  }

  function split(value: number) {
    fraction = Math.max(36, Math.min(64, value))
  }
</script>

{#if visible && !expanded}
  <div class="compact">
    <FloatingWidgetButton {dragging} showTools drag={drag.handlers} dragLabel={words.meetingDrag}
      expandLabel={words.meetingPanelExpand} closeLabel={words.close} expand={() => size(true)} {close}>
      <button class="launch" type="button" disabled={!session} aria-label={words.meetingPanel}
        title={session?.live?.state === 'warming' ? words.meetingLiveWarming : words.meetingPanel}
        {...drag.handlers} onclick={(event) => { if (!event.detail || !drag.wasDragged()) size(true) }}>
        <Captions size={20} />{#if session?.active && !session.paused}<i class="dot"></i>{/if}
      </button>
    </FloatingWidgetButton>
  </div>
{/if}

<section class="widget" hidden={!expanded || !visible} aria-label={words.meetingPanel}>
  <header class="row titlebar">
    <div class="row grip" title={words.meetingDrag} {...drag.handlers}>
      <GripHorizontal size={16} /><strong title={session?.title}>{session?.title || words.meetingPanel}</strong>
    </div>
    {#if session?.id}
      <div class="row clock" title={session.active ? session.source : words.meetingRecordingEnded}>
        {#if session.active && !session.paused}<i class="dot"></i>{/if}
        <time>{clockText(session.elapsed)}</time>
      </div>
      {#if session.active || pending === 'stop'}
        <Button tone="icon" label={session.paused ? words.resumeRecording : words.pauseRecording}
          disabled={Boolean(pending)} onclick={() => void record(session?.paused ? 'resume' : 'pause')}>
          {#if session.paused}<Play />{:else}<Pause />{/if}
        </Button>
        <Button tone="record" disabled={Boolean(pending)} onclick={() => void record('stop')}>
          <Square size={14} fill="currentColor" />{pending === 'stop' ? words.meetingRecordingSaving : words.stopRecording}
        </Button>
      {:else}
        <span class="ended muted" role="status">{words.meetingRecordingEnded}</span>
        <Button tone="record" disabled={Boolean(pending)} onclick={() => void record('start')}>
          <Circle size={14} fill="currentColor" />{pending === 'start' ? words.meetingRecordingStarting : words.startRecording}
        </Button>
      {/if}
      {#if session.active && panel}
        <Button tone="icon" label={words.meetingNotes} expanded={tools} onclick={() => { tools = !tools }}><Bookmark /></Button>
      {/if}
    {/if}
    <Button tone="icon" label={words.hideMeetingPanel} onclick={() => size(false)}><ChevronDown /></Button>
    <Button tone="icon" label={words.close} onclick={close}><X /></Button>
  </header>
  {#if issue}<small class="muted" role="alert">{issue}</small>{/if}
  {#if session?.notice}<small class="muted" role="status">{session.notice}</small>{/if}
  {#if session && !session.id}
    <div class="idle">
      <p class="muted" role="status">{words.meetingRecordingIdle}</p>
      <Button tone="record" disabled={Boolean(pending)} onclick={() => void record('start')}>
        <Circle size={14} fill="currentColor" />{pending === 'start' ? words.meetingRecordingStarting : words.startRecording}
      </Button>
    </div>
  {/if}
  <div class="columns" hidden={tools || !session?.id} style:grid-template-columns={columns} bind:this={body}>
    <div class="column">
      {#if leftClosed}
        <button class="rail" type="button" aria-label={words.showMeetingAgenda} aria-expanded="false"
          onclick={() => { leftClosed = false }}><PanelLeftOpen /><span>{words.meetingAgendaHeading}</span></button>
      {/if}
      <div class="pane" hidden={leftClosed}>
        {#if panel && session}
          {#key session.id}
            {@const id = session.id}
            <AgendaDocument {initial} {words} {openLink} collapse={() => collapse('agenda')}
              save={(markdown) => api.meetingWidget({ action: 'save', id, markdown })}
              download={() => api.meetingWidget({ action: 'download', id })} />
          {/key}
        {:else if agendaIssue && session?.id}
          <p class="loading" role="alert">{words.meetingAgendaLoadError}
            <button class="text-link" type="button" onclick={() => session && void loadAgenda(session.id)}>{words.retry}</button>
          </p>
        {:else}<p class="loading" role="status">{words.initializing}</p>{/if}
      </div>
    </div>
    {#if !leftClosed && !rightClosed}
      <button type="button" class="divider" title={words.meetingSplit} aria-label={words.meetingSplit}
        onpointerdown={(event) => event.currentTarget.setPointerCapture(event.pointerId)}
        onpointermove={(event) => {
          if (!body || !event.currentTarget.hasPointerCapture(event.pointerId)) return
          const bounds = body.getBoundingClientRect()
          split((event.clientX - bounds.left) * 100 / bounds.width)
        }}
        onkeydown={(event) => {
          if (event.key === 'ArrowRight' || event.key === 'ArrowLeft') {
            event.preventDefault()
            split(fraction + (event.key === 'ArrowRight' ? 2 : -2))
          }
        }}><span><GripVertical size={12} /></span></button>
    {:else}<div></div>{/if}
    <div class="column right">
      {#if rightClosed}
        <button class="rail" type="button" aria-label={words.showMeetingLive} aria-expanded="false"
          onclick={() => { rightClosed = false }}><PanelRightOpen /><span>{words.meetingLiveText}</span></button>
      {/if}
      <div class="pane" hidden={rightClosed}>
        {#if session?.id}
          {#key session.id}
            <LiveTranscript live={session.live} elapsed={session.elapsed} {words} collapse={() => collapse('live')} />
          {/key}
        {/if}
      </div>
    </div>
  </div>
  {#if tools && session && panel}
    <div class="tools">
      <MeetingPanel {panel} {words} title={session.title} source={session.source} elapsed={session.elapsed} save={annotate} toolsOnly />
    </div>
  {/if}
  <button class="resizer" type="button" aria-label={words.meetingResize} title={words.meetingResize} {...resize.handlers}
    onkeydown={(event) => {
      const direction = event.key
      if (direction === 'ArrowLeft' || direction === 'ArrowRight' || direction === 'ArrowUp' || direction === 'ArrowDown') {
        event.preventDefault()
        void api.meetingWidget({ action: 'resize', direction }).catch(() => {})
      }
    }}>
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-linecap="round" aria-hidden="true"><path d="m4 20 16-16m-10 16 10-10m-4 10 4-4"/></svg>
  </button>
</section>

<style>
  .compact { height: 100vh; }
  .launch { position: relative; width: 44px; height: 44px; display: grid; place-items: center; padding: 0;
    border-radius: 50%; border: 1px solid var(--line-strong); background: var(--surface); touch-action: none; }
  .launch:hover { background: var(--hover); }
  .dot { width: 7px; height: 7px; border-radius: 50%; background: var(--danger); }
  .launch .dot { position: absolute; top: 4px; right: 4px; box-shadow: 0 0 0 2px var(--surface); }
  .widget { position: relative; height: 100vh; display: flex; flex-direction: column; overflow: hidden;
    border: 1px solid var(--line-strong); border-radius: 12px; background: var(--surface); }
  [hidden] { display: none !important; }
  .titlebar { flex: none; min-height: 42px; padding: 0 9px 0 13px; border-bottom: 1px solid var(--line); gap: 2px; }
  .titlebar :global(.button) { min-height: 29px; white-space: nowrap; }
  .titlebar :global(.button.icon) { width: 29px; }
  .titlebar :global(.button.record), .ended { font-size: 12px; margin-inline-end: 5px; }
  .ended { white-space: nowrap; }
  .idle { margin: auto; display: grid; justify-items: center; gap: 12px; }
  .idle p { margin: 0; }
  .grip { min-width: 0; flex: 1; align-self: stretch; cursor: grab; user-select: none; touch-action: none; }
  .grip:active { cursor: grabbing; }
  .grip strong { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .grip :global(svg) { color: var(--muted); }
  .clock { gap: 5px; margin-inline-end: 7px; font-size: 12px; }
  .columns { display: grid; flex: 1; min-height: 0; }
  .column, .pane { min-width: 0; min-height: 0; height: 100%; }
  .rail { display: flex; flex-direction: column; align-items: center; gap: 8px; height: 100%; min-width: 36px;
    background: var(--soft); padding: 9px 5px; border: 0; border-inline-end: 1px solid var(--line); }
  .right .rail { margin-inline-start: auto; border-inline-end: 0; border-inline-start: 1px solid var(--line); }
  .rail span { writing-mode: vertical-rl; color: var(--muted); }
  .rail:hover, .resizer:hover { background: var(--hover); }
  .divider { position: relative; background: transparent; border: 0; padding: 0; touch-action: none; color: var(--muted); }
  button.divider { cursor: col-resize; }
  .divider::before { content: ''; position: absolute; top: 0; bottom: 0; left: 4px; width: 1px; background: var(--line); }
  .divider span { display: grid; place-content: center; position: absolute; top: calc(50% - 14px); width: 8px; height: 28px;
    border: 1px solid var(--line-strong); border-radius: 5px; background: var(--surface); }
  .resizer { position: absolute; right: 1px; bottom: 1px; display: grid; place-items: center; width: 24px; height: 24px;
    padding: 3px; background: var(--surface); border: 0; border-radius: 4px 0 9px 0; color: var(--accent); touch-action: none; }
  button.resizer { cursor: nwse-resize; }
  .tools { padding-top: 10px; overflow: auto; }
  .loading { padding: 16px; }
</style>
