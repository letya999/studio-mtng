<script lang="ts">
  import { onMount } from 'svelte'
  import { CalendarDays, CloudUpload, LogOut, Mic, Square, X } from '@lucide/svelte'
  import { wordsFor } from '../shared/i18n'
  import { applyTheme } from '../renderer/shared/theme'
  import { openCapture } from '../renderer/shared/capture'
  import { clockText } from '../renderer/shared/duration'
  import Archive from '../renderer/features/archive/Archive.svelte'
  import Button from '../renderer/shared/ui/Button.svelte'
  import icon from '../../resources/icon.png'

  let locale = $state<'ru' | 'en'>(localStorage.getItem('language') === 'en' ? 'en' : 'ru')
  let words = $derived(wordsFor(locale))
  let signed = $state(false)
  let expired = $state(false)
  let loaded = $state(false)
  let username = $state('')
  let password = $state('')
  let busy = $state(false)
  let error = $state('')
  let mode = $state<'file' | 'record' | ''>('')
  let title = $state('')
  let split = $state(false)
  let screen = $state(false)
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

  async function post<T>(action: string, body: BodyInit): Promise<T> {
    if (expired && action !== 'login') throw new Error('401')
    const res = await fetch('/api/' + action, { method: 'POST', body, headers: { 'X-Studio': 'web' } })
    if (res.status === 401 && action !== 'login') {
      // Keep the recording controls and unsaved drafts mounted across a session renewal.
      expired = signed
      error = loaded ? words.archiveExpired : ''
    }
    if (!res.ok) throw new Error(String(res.status))
    return res.json()
  }
  function request<T>(action: string, data: Record<string, unknown>): Promise<T> {
    return post<T>(action, JSON.stringify(data))
  }
  onMount(() => {
    applyTheme()
    void request('list', {}).then(() => { signed = true }).catch(e => {
      if (e.message !== '401') error = words.archiveFailed
    }).finally(() => { loaded = true })
    return () => { if (capture) void capture.close(); if (copy) URL.revokeObjectURL(copy) }
  })

  async function sign(login: boolean) {
    busy = true
    error = ''
    try {
      await request(login ? 'login' : 'logout', login ? { username: username.trim(), password } : {})
      signed = login
      expired = false
      if (!login) { clear(); username = '' }
    } catch (e) {
      error = String(e).includes('429') ? words.archiveWait
        : /400|401/.test(String(e)) ? words.processingLoginError : words.archiveFailed
    } finally { password = ''; busy = false }
  }

  function clear() {
    if (copy) URL.revokeObjectURL(copy)
    copy = ''; file = undefined; mode = ''; title = ''; error = ''; original = ''; started = ''
    progress = 0; seconds = 0
  }
  function select(value?: File) {
    if (!value) return
    file = value
    id = crypto.randomUUID().replaceAll('-', '')
    original = ''
    title = value.name.replace(/\.[^.]+$/, '')
    started = new Date(value.lastModified).toISOString()
    progress = 0
  }
  async function record() {
    busy = true
    error = ''
    try {
      capture = await openCapture(screen ? 'screen' : 'microphone', screen)
      const { recorder, display, microphone, close } = capture
      const chunks: Blob[] = []
      const start = Date.now()
      recorder.ondataavailable = ({ data }) => { if (data.size) chunks.push(data) }
      const stop = () => { if (recorder.state !== 'inactive') recorder.stop() }
      for (const track of [...(display?.getTracks() ?? []), ...microphone.getTracks()]) track.onended = stop
      recorder.onerror = () => { error = words.archiveCaptureError; stop() }
      recorder.start(1000)
      recording = true
      const timer = setInterval(() => { seconds = (Date.now() - start) / 1000 }, 500)
      recorder.onstop = () => {
        clearInterval(timer)
        void close()
        capture = undefined
        recording = false
        const name = words.recording + ' ' + new Date(start).toLocaleString(locale).replace(/[/:]/g, '-')
        const blob = new File(chunks, name + '.webm', { type: recorder.mimeType, lastModified: start })
        if (!blob.size) { error = words.archiveCaptureError; return }
        select(blob)
        copy = URL.createObjectURL(blob)
      }
    } catch {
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
      const route = 'upload/' + id + '/'
      let offset = 0
      if (!original) {
        const resume = await post<{ offset: number; original?: string }>(route + '0/' + file.size, '')
        offset = resume.offset
        original = resume.original ?? ''
      }
      while (!original) {
        const part = await post<{ offset: number; original?: string }>(route + offset + '/' + file.size,
          file.slice(offset, offset + 4 * 1024 ** 2))
        if (part.offset <= offset || part.offset > file.size) throw new Error()
        progress = Math.round(part.offset / file.size * 100)
        original = part.original ?? ''
        offset = part.offset
      }
      await request('register', { id, title, started, original, ext: file.name.split('.').pop()?.toLowerCase(), speakers: split ? -1 : 0 })
      clear()
      await archive?.refresh()
    } catch {
      error = words.archiveFailed
    } finally { busy = false }
  }
</script>

<svelte:window onbeforeunload={(event) => {
  if (recording || copy || (busy && file)) { event.preventDefault(); event.returnValue = true }
}} />
<svelte:head><link rel="icon" href={icon} /></svelte:head>
<header>
  <div class="row spread">
    <strong class="row"><img src={icon} alt="" width="34" height="34" /> Studio Meeting</strong>
    <div class="row">
      <select bind:value={locale} aria-label={words.language}><option value="ru">RU</option><option value="en">EN</option></select>
      {#if signed && !expired}<Button tone="icon" label={words.archiveExit} disabled={busy || recording || !!copy} onclick={() => sign(false)}><LogOut /></Button>{/if}
    </div>
  </div>
</header>
{#if loaded && (!signed || (expired && !recording))}
  <main class="login">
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
  </main>
{/if}
{#if signed}
  <main class="stack workspace" class:locked={expired && !recording}>
    <div class="row spread wrap">
      <h1>{words.library}</h1>
      {#if !mode}
        <div class="row wrap">
          <Button onclick={() => { mode = 'file' }}><CloudUpload />{words.archiveLoad}</Button>
          <Button tone="primary" onclick={() => { mode = 'record' }}><Mic />{words.archiveNew}</Button>
        </div>
      {/if}
    </div>
    {#if mode}
      <section class="panel stack">
        <div class="row spread"><h2>{mode === 'record' ? words.archiveNew : words.archiveLoad}</h2>
          {#if !recording}<Button tone="icon" label={words.cancel} disabled={busy} onclick={clear}><X /></Button>{/if}
        </div>
        {#if mode === 'file'}
          <input aria-label={words.archiveFile} type="file" disabled={busy} accept=".mp3,.mp4,.wav,.ogg,.webm,.mkv,.m4a,.mov,.flac,.aac" onchange={e => select(e.currentTarget.files?.[0])} />
        {:else if recording}
          <div class="row">
            <Button tone="record" onclick={() => capture?.recorder.stop()}><Square />{words.stopRecording}</Button>
            <span>{clockText(seconds)}</span>
          </div>
        {:else if copy}
          <p>{words.archiveCaptured}</p>
          <a href={copy} download={file?.name}>{words.archiveLocalCopy}</a>
        {:else}
          <label class="field">{words.recordingMode}
            <select bind:value={screen} disabled={busy}>
              <option value={false}>{words.captureMicrophone}</option><option value={true}>{words.archiveCapture}</option>
            </select>
          </label>
          <Button tone="primary" disabled={busy} onclick={record}><Mic />{words.archiveStart}</Button>
        {/if}
        {#if file}
          <label class="field">{words.title}<input maxlength="500" bind:value={title} disabled={busy} /></label>
          <label class="row"><input type="checkbox" bind:checked={split} disabled={busy} />{words.archiveShare}</label>
          <Button tone="primary" disabled={busy || !title.trim() || !file.size} onclick={upload}>
            {busy ? words.archiveWorking + ' ' + progress + '%' : words.archiveProcess}
          </Button>
        {/if}
        {#if error}<p role="alert">{error}</p>{/if}
      </section>
    {:else if error}<p role="alert">{error}</p>{/if}
    <div class="panel"><Archive bind:this={archive} {words} {locale} {request} web /></div>
  </main>
{/if}

<style>
  header { background: var(--surface); border-bottom: 1px solid var(--line); padding: 14px 20px; }
  header > div, main { max-width: 1050px; margin: auto; }
  header strong { letter-spacing: -.4px; font-size: 17px; }
  header select { border: none; }
  .workspace { padding: 36px 18px; gap: 22px; }
  .locked { display: none; }
  .panel { background: var(--surface); border-radius: 14px; border: 1px solid var(--line); box-shadow: 0 4px 15px #11264305; }
  section { padding: 22px; gap: 16px; }
  .login { display: grid; align-content: center; justify-items: center; min-height: calc(90dvh - 70px); padding: 22px; }
  .login form { padding: clamp(22px, 5vw, 38px); width: min(100%, 410px); gap: 18px; }
  .login :global(button), .login input { min-height: 43px; font-size: 14px; }
  .mark { display: grid; place-items: center; background: var(--accent-soft); color: var(--accent); width: 46px; height: 46px; border-radius: 12px; }
  .mark :global(svg) { width: 23px; height: 23px; }
  p { line-height: 1.55; }
  [role=alert] { color: var(--danger); }
  a { color: var(--accent); }
  @media(max-width: 500px) { .workspace { padding: 22px 10px; } }
</style>
