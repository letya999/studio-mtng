<script lang="ts">
  import { onMount, setContext } from 'svelte'
  import { CalendarDays, Circle, LogOut, Mic, Pause, Play, Square, X } from '@lucide/svelte'
  import { BrowserJournal } from '../renderer/shared/browserJournal.svelte'
  import { wordsFor } from '../shared/i18n'
  import { applyTheme } from '../renderer/shared/theme'
  import { openCapture } from '../renderer/shared/capture'
  import { clockText } from '../renderer/shared/duration'
  import Archive from '../renderer/Archive.svelte'
  import { installed, preferences, type Listing } from '../renderer/features/archive/client'
  import type { DiagnosticEntry, LiveMeetingText, Meeting } from '../shared/contracts'
  import { LiveMeeting } from '../shared/liveMeeting'
  import { liveCapture } from '../renderer/shared/liveCapture'
  import { pcmRate } from '../renderer/shared/streamPcm'
  import LiveTranscript from '../renderer/features/recording/LiveTranscript.svelte'
  import Button from '../renderer/shared/ui/Button.svelte'
  import { uploadFile } from './upload'
  import icon from '../../resources/icon.png'

  let locale = $state<'ru' | 'en'>(localStorage.getItem('language') === 'en' ? 'en' : 'ru')
  let words = $derived(wordsFor(locale))
  let signed = $state(false)
  let expired = $state(false)
  let loaded = $state(false)
  let renewal = $state<HTMLDialogElement>()
  let username = $state('')
  let password = $state('')
  let busy = $state(false)
  let error = $state('')
  let mode = $state<'file' | 'record' | ''>('')
  let title = $state('')
  let prefs = $state(preferences())
  let devices = $state<MediaDeviceInfo[]>([])
  let remaining = $state<File[]>([])
  let attendees = $state('')
  let notes = $state('')
  let linked = $state('')
  let paused = $state(false)
  let live = $state<LiveMeetingText>()
  let preview = $state(true)
  let stream: LiveMeeting | undefined
  let context: AudioContext | undefined
  let generation = 0
  let pausedAt = 0
  let began = 0
  let timer: ReturnType<typeof setInterval>
  let stopPending = $state(false)
  let file = $state<File>()
  let copy = $state('')
  let id = ''
  let original = ''
  let started = ''
  let progress = $state(0)
  let seconds = $state(0)
  let recording = $state(false)
  let capture: Awaited<ReturnType<typeof openCapture>> | undefined
  let archive = $state<Archive>()

  $effect(() => {
    localStorage.setItem('language', locale)
    document.documentElement.lang = locale
  })

  // A calendar or editor dialog may already be modal when the session expires.
  $effect(() => { renewal?.showModal() })

  const journal = setContext(BrowserJournal, new BrowserJournal())
  let lastList = ''
  async function post<T>(action: string, body: BodyInit): Promise<T> {
    if (expired && action !== 'login') throw new Error('401')
    const started = performance.now()
    const event = action.split('/')[0]
    let res: Response
    try {
      res = await fetch('/api/' + action, { method: 'POST', body, headers: { 'X-Studio': 'web' } })
    } catch (error) {
      journal.write(event, { durationMs: Math.round(performance.now() - started), reason: 'network' }, true)
      throw error
    }
    const durationMs = Math.round(performance.now() - started)
    // A polling snapshot, live PCM packet or upload chunk must not crowd out user actions.
    if (!res.ok || !['list', 'live', 'upload', 'diagnostics'].includes(event)) {
      journal.write(event, { status: res.status, durationMs }, !res.ok)
    }
    if (res.status === 401 && action !== 'login') {
      // Keep the recording controls and unsaved drafts mounted across a session renewal.
      expired = signed
      error = loaded ? words.archiveExpired : ''
    }
    if (!res.ok) throw new Error(String(res.status))
    const result = await res.json()
    if (event === 'list') {
      const meetings = (result as Listing).meetings
      const active = meetings.filter(row => row.state === 'running' || row.state === 'queued').length
      const key = meetings.length + ':' + active + ':' + meetings.map(row => row.revision).join(',')
      if (key !== lastList) journal.write(event, { status: res.status, durationMs, meetings: meetings.length, active })
      lastList = key
    }
    if (event === 'dictate' && journal.trace && typeof result === 'string' && result) {
      journal.phrases = [result, ...journal.phrases.slice(0, 99)]
    }
    return result
  }
  async function request<T>(action: string, data: Record<string, unknown>): Promise<T> {
    if (action === 'diagnostics') {
      let server: DiagnosticEntry[] = []
      try { server = await post<DiagnosticEntry[]>('diagnostics', '{}') }
      catch { /* The browser log remains available if the server is offline. */ }
      return journal.recent(server) as T
    }
    return post<T>(action, JSON.stringify(data))
  }
  onMount(() => {
    applyTheme()
    journal.write('app.started')
    const failure = (event: Event) => journal.write('browser.' + event.type, {}, true)
    window.addEventListener('error', failure)
    window.addEventListener('unhandledrejection', failure)
    void request('list', {}).then(() => { signed = true }).catch(e => {
      if (e.message !== '401') error = words.archiveFailed
    }).finally(() => { loaded = true })
    return () => {
      window.removeEventListener('error', failure)
      window.removeEventListener('unhandledrejection', failure)
      journal.setTrace(false)
      closeLive()
      if (capture) void capture.close()
      if (copy) URL.revokeObjectURL(copy)
    }
  })

  async function sign(login: boolean) {
    busy = true
    error = ''
    try {
      await request(login ? 'login' : 'logout', login ? { username: username.trim(), password } : {})
      signed = login
      expired = false
      if (!login) { clear(); username = ''; lastList = ''; journal.clear() }
    } catch (e) {
      error = String(e).includes('429') ? words.archiveWait
        : /400|401/.test(String(e)) ? words.processingLoginError : words.archiveFailed
    } finally { password = ''; busy = false }
  }

  async function microphones() {
    try { devices = (await navigator.mediaDevices.enumerateDevices()).filter(d => d.kind === 'audioinput' && d.deviceId) }
    catch { error = words.audioUnavailable }
  }
  function begin(meeting?: Meeting, record = true) {
    if (mode) return
    mode = record ? 'record' : 'file'
    if (meeting) {
      linked = meeting.id
      title = meeting.title
      attendees = meeting.attendees.join(', ')
    }
    void microphones()
  }
  function clear() {
    remaining = []; linked = ''; notes = ''; attendees = ''; paused = false; stopPending = false; live = undefined
    if (copy) URL.revokeObjectURL(copy)
    copy = ''; file = undefined; mode = ''; title = ''; error = ''; original = ''; started = ''
    progress = 0; seconds = 0
  }
  function select(value?: File) {
    if (!value) return
    file = value
    id = crypto.randomUUID().replaceAll('-', '')
    original = ''
    if (!title || (mode === 'file' && !linked)) title = value.name.replace(/\.[^.]+$/, '')
    started = new Date(value.lastModified).toISOString()
    progress = 0
  }
  function closeLive() {
    clearInterval(timer)
    stream?.stop()
    stream = undefined
    if (context && context.state !== 'closed') void context.close()
    context = undefined
  }
  function pause() {
    const recorder = capture?.recorder
    if (recorder?.state === 'recording') {
      recorder.pause(); journal.write('recording.paused'); pausedAt = Date.now(); paused = true
    } else if (recorder?.state === 'paused') {
      began += Date.now() - pausedAt; generation++
      recorder.resume(); journal.write('recording.resumed'); paused = false
    }
  }
  async function record() {
    busy = true
    error = ''
    try {
      capture = await openCapture(prefs.capture === 'mic' ? 'microphone' : 'screen', prefs.capture === 'screen', prefs.input)
      const { recorder, display, microphone, close } = capture
      const chunks: Blob[] = []
      const start = Date.now()
      recorder.ondataavailable = ({ data }) => { if (data.size) chunks.push(data) }
      const stop = () => { if (recorder.state !== 'inactive') recorder.stop() }
      for (const track of [...(display?.getTracks() ?? []), ...microphone.getTracks()]) track.onended = stop
      recorder.onerror = () => { journal.write('recording.failed', {}, true); error = words.archiveCaptureError; stop() }
      recorder.start(1000)
      journal.write('recording.started', { screen: !!display, live: prefs.live })
      began = start
      recording = true
      preview = prefs.panelAuto !== false && !(display && prefs.hideOnShare)
      if (prefs.live) {
        try {
          const pcm = new AudioContext({ sampleRate: pcmRate })
          context = pcm
          const session = new LiveMeeting({ call: <T,>(_name: string, data = {}) => request<T>('live', data) }, 'server', undefined, true)
          stream = session
          void liveCapture(pcm, microphone, display, () => context === pcm, () => recorder.state === 'recording',
            () => generation, () => Date.now() - began, (track, frame, offset) => session.audio(track, frame, offset))
            .catch(() => { if (stream === session) { session.stop(); stream = undefined; live = { state: 'unavailable', lines: [] } } })
        } catch { live = { state: 'unavailable', lines: [] } }
      }
      timer = setInterval(() => {
        if (!paused) seconds = (Date.now() - began) / 1000
        if (stream) live = stream.snapshot(seconds)
      }, 300)
      recorder.onstop = () => {
        closeLive()
        void close()
        capture = undefined
        recording = false; stopPending = false
        const name = words.recording + ' ' + new Date(start).toLocaleString(locale).replace(/[/:]/g, '-')
        const blob = new File(chunks, name + '.webm', { type: recorder.mimeType, lastModified: start })
        journal.write('recording.stopped', { bytes: blob.size, durationMs: Date.now() - began }, !blob.size)
        if (!blob.size) { error = words.archiveCaptureError; return }
        select(blob)
        copy = URL.createObjectURL(blob)
      }
    } catch {
      journal.write('recording.failed', { stage: 'capture' }, true)
      await capture?.close()
      capture = undefined
      error = words.archiveCaptureError
    } finally { busy = false }
  }
  async function upload() {
    if (!file || !title.trim() || busy) return
    busy = true
    error = ''
    try {
      while (file) {
        if (!original) {
          const start = performance.now()
          original = await uploadFile(id, file, post, value => { progress = value })
          journal.write('upload', { bytes: file.size, durationMs: Math.round(performance.now() - start) })
        }
        await request('register', { id, title, started, original,
          ext: file.name.split('.').pop()?.toLowerCase(), speakers: prefs.speakers, model: prefs.model || undefined,
          attendees, event: linked, notes })
        if (!remaining.length) break
        title = ''
        select(remaining.shift())
      }
      clear()
      await archive?.uploaded()
    } catch {
      if (!expired) error = words.archiveFailed
    } finally { busy = false }
  }
</script>

<svelte:window onbeforeunload={(event) => {
  if (recording || copy || (busy && file)) { event.preventDefault(); event.returnValue = true }
}} />
<svelte:head><link rel="icon" href={icon} /></svelte:head>
{#if !signed || (expired && !recording)}
<header>
  <div class="row spread">
    <strong class="row"><img src={icon} alt="" width="34" height="34" /> Studio Meeting</strong>
    <div class="row">
      <select bind:value={locale} aria-label={words.language}><option value="ru">RU</option><option value="en">EN</option></select>
    </div>
  </div>
</header>
{/if}
{#if loaded && !signed}
  <main class="login">{@render loginForm()}</main>
{:else if expired && !recording}
  <dialog bind:this={renewal} class="renewal" aria-label={words.archiveLogin} oncancel={e => e.preventDefault()}>
    <div class="login">{@render loginForm()}</div>
  </dialog>
{/if}
{#snippet loginForm()}
  <form class="panel stack" onsubmit={e => { e.preventDefault(); void sign(true) }}>
    <div class="mark"><CalendarDays /></div>
    <h1>{words.archiveLogin}</h1>
    <p class="muted">{words.archiveIntro}</p>
    {#if copy}<a href={copy} download={file?.name}>{words.archiveLocalCopy}</a>{/if}
    <label class="field">{words.processingUsername}<input required autocomplete="username" maxlength="80" bind:value={username} /></label>
    <label class="field">{words.processingPassword}<input required autocomplete="current-password" type="password" maxlength="256" bind:value={password} /></label>
    {#if error}<p role="alert">{error}</p>{/if}
    <Button type="submit" tone="primary" disabled={busy || !username.trim() || !password}>{words.archiveLogin}</Button>
  </form>
{/snippet}
{#if signed}
  <main class="workspace" class:locked={expired && !recording}>
    <Archive bind:this={archive} {words} bind:locale {request} web bind:prefs {sources} {processing} captureLocked={busy || !!mode}
      importFile={!mode ? () => begin(undefined, false) : undefined} locked={busy} start={!mode ? begin : undefined}>
      {#snippet actions()}
        {#if !mode}
          <Button tone="primary" onclick={() => begin()}><Circle fill="currentColor" />{words.startRecording}</Button>
        {:else if recording}
          <Button tone="record" disabled={stopPending} onclick={() => {
            if (capture && capture.recorder.state !== 'inactive') { stopPending = true; capture.recorder.stop() }
          }}><Square />{words.stopRecording}</Button>
          <Button tone="icon" label={paused ? words.resumeRecording : words.pauseRecording} disabled={stopPending} onclick={pause}>
            {#if paused}<Play />{:else}<Pause />{/if}
          </Button>
          <span>{clockText(seconds)}</span>
        {/if}
      {/snippet}
      {#snippet exit()}
        <button type="button" role="menuitem" tabindex="-1" disabled={busy || recording || !!copy}
          onclick={() => sign(false)}><LogOut />{words.archiveExit}</button>
      {/snippet}
      {#snippet panel(list, events)}
        {#if mode}
          <section class="panel stack">
            <div class="row spread">
              <h2>{mode === 'record' ? words.archiveNew : words.archiveLoad}</h2>
              {#if !recording}<Button tone="icon" label={words.cancel} disabled={busy}
                onclick={() => { if (!copy || confirm(words.archiveDiscard)) clear() }}><X /></Button>{/if}
            </div>
            {#if mode === 'file'}
              <input aria-label={words.archiveFile} type="file" multiple disabled={busy} accept=".mp3,.mp4,.wav,.ogg,.webm,.mkv,.m4a,.mov,.flac,.aac"
                onchange={e => {
                  const files = Array.from(e.currentTarget.files ?? [])
                  if (!files.length) return
                  remaining = files.slice(1)
                  select(files[0])
                }} />
              {#if remaining.length}<span>{words.archiveFiles} · {remaining.length + 1}</span>{/if}
            {:else if recording}
              {#if prefs.live && preview}
                <div class="live"><LiveTranscript {words} {live} elapsed={seconds} collapse={() => { preview = false }} /></div>
              {:else if prefs.live}
                <Button onclick={() => { preview = true }}>{words.meetingPanel}</Button>
              {/if}
              <Button onclick={() => { notes += (notes ? '\n' : '') + '[' + clockText(seconds) + '] ' }}>{words.saveNote} · {clockText(seconds)}</Button>
            {:else if copy}
              <p>{words.archiveCaptured}</p>
              <a href={copy} download={file?.name}>{words.archiveLocalCopy}</a>
            {:else}
              {@render sources(true)}
            {/if}
            {#if file || mode === 'record'}
              <div class="columns">
                {#if events.length}
                  <label class="field">{words.pickEvent}
                    <select bind:value={linked} disabled={busy} onchange={e => {
                      const event = events.find(item => item.id === e.currentTarget.value)
                      if (event) { title = event.title; attendees = event.attendees.join(', ') }
                    }}>
                      <option value="">{words.noLinkedEvent}</option>
                      {#each events as item}<option value={item.id}>{item.title} · {new Date(item.start).toLocaleDateString(locale)}</option>{/each}
                    </select>
                  </label>
                {/if}
                <label class="field">{words.title}<input maxlength="500" bind:value={title} disabled={busy} /></label>
                <label class="field">{words.attendees}<input maxlength="8000" bind:value={attendees} disabled={busy} /></label>
              </div>
              <label class="field">{words.archiveNotes}<textarea rows="2" bind:value={notes} disabled={busy} maxlength="64000"></textarea></label>
            {/if}
            {#if file}
              {@render processing(list)}
              <Button tone="primary" disabled={busy || !title.trim() || !file.size} onclick={upload}>
                {busy ? words.archiveWorking + ' ' + progress + '%' : words.archiveProcess}
              </Button>
            {:else if mode === 'record' && !recording}
              <Button tone="primary" disabled={busy} onclick={record}><Mic />{words.archiveStart}</Button>
            {/if}
            {#if error}<p role="alert">{error}</p>{/if}
          </section>
        {:else if error}<p role="alert">{error}</p>{/if}
      {/snippet}
    </Archive>
  </main>
{/if}

{#snippet processing(list?: Listing)}
  <div class="columns">
    <label class="field">{words.model}
      <select value={prefs.model || list?.defaultModel} disabled={busy} onchange={e => { prefs.model = e.currentTarget.value }}>
        {#each installed(list) as model}<option>{model}</option>{/each}
      </select>
    </label>
    <label class="row"><input type="checkbox" checked={!!prefs.speakers} disabled={busy}
      onchange={e => { prefs.speakers = e.currentTarget.checked ? -1 : 0 }} />{words.archiveShare}</label>
    {#if prefs.speakers}
      <label class="field">{words.speakerCount} · {words.archiveSplitHint}
        <input type="number" min="0" max="30" disabled={busy} value={Math.max(0, prefs.speakers)}
          onchange={e => { prefs.speakers = +e.currentTarget.value || -1 }} />
      </label>
    {/if}
  </div>
{/snippet}

{#snippet sources(quick = false)}
  <div class="columns">
    <label class="field">{words.captureModeLabel}
      <select bind:value={prefs.capture} disabled={busy || recording}>
        <option value="mic">{words.captureMicrophone}</option>
        <option value="video">{words.archiveScreen}</option>
        <option value="screen">{words.archiveCapture}</option>
      </select>
    </label>
    {#if quick}
      <label class="field">{words.audioInput}
        <select bind:value={prefs.input} disabled={busy || recording} onfocus={microphones}>
          <option value="">{words.audioSystem}</option>
          {#each devices as device, index}<option value={device.deviceId}>{device.label || words.audioInput + ' ' + (index + 1)}</option>{/each}
        </select>
      </label>
    {/if}
  </div>
  <label class="check"><input type="checkbox" bind:checked={prefs.live} disabled={busy || recording} />{words.processingLive}</label>
  {#if !quick && prefs.live}
    <label class="check"><input type="checkbox" checked={prefs.panelAuto ?? true} disabled={busy || recording}
      onchange={event => prefs.panelAuto = event.currentTarget.checked} />{words.webPanelAuto}</label>
    {#if prefs.panelAuto !== false && prefs.capture !== 'mic'}
      <label class="check"><input type="checkbox" checked={prefs.hideOnShare ?? false} disabled={busy || recording}
        onchange={event => prefs.hideOnShare = event.currentTarget.checked} />{words.webCollapseOnShare}</label>
    {/if}
  {/if}
{/snippet}

<style>
  header { background: var(--surface); border-bottom: 1px solid var(--line); padding: 14px 20px; }
  header > div, .login { max-width: 1050px; margin: auto; }
  header strong { letter-spacing: -.4px; font-size: 17px; }
  header select { border: none; }
  .workspace { height: 100dvh; }
  .columns { display: grid; grid-template-columns: repeat(auto-fit,minmax(min(220px,100%),1fr)); gap: 12px; }
  .live { min-height: 200px; height: 245px; overflow: auto; }
  .locked { display: none; }
  .panel { background: var(--surface); border-radius: 14px; border: 1px solid var(--line); box-shadow: 0 4px 15px #11264305; }
  section { margin: 0 17px 10px; padding: 17px; gap: 12px; max-height: 66dvh; overflow: auto; flex-shrink: 0; }
  section > * { flex-shrink: 0; }
  .login { display: grid; align-content: center; justify-items: center; min-height: calc(90dvh - 70px); padding: 22px; }
  .renewal { border: 0; background: transparent; box-shadow: none; }
  .renewal .login { min-height: auto; padding: 0; }
  .login form { padding: clamp(22px, 5vw, 38px); width: min(100%, 410px); gap: 18px; }
  .login :global(button), .login input { min-height: 43px; font-size: 14px; }
  .mark { display: grid; place-items: center; background: var(--accent-soft); color: var(--accent); width: 46px; height: 46px; border-radius: 12px; }
  .mark :global(svg) { width: 23px; height: 23px; }
  p { line-height: 1.55; }
  [role=alert] { color: var(--danger); }
  a { color: var(--accent); }
  @media(max-width: 500px) { section { margin-inline: 9px; padding: 12px; } }
</style>
