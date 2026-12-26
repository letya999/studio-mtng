<script lang="ts">
  import { onMount, tick } from 'svelte'
  import { ArrowLeft, Check, ChevronRight, Copy, Download, FileAudio2, Film, FolderOpen, Pencil, RefreshCw, Search } from '@lucide/svelte'
  import type { Words } from '../../../shared/i18n'
  import type { Locale, Meeting } from '../../../shared/contracts'
  import CalendarGrid from '../../entities/calendar/CalendarGrid.svelte'
  import Button from '../../shared/ui/Button.svelte'
  import Markdown from '../../shared/ui/Markdown.svelte'
  import AudioPlayer from '../../shared/ui/AudioPlayer.svelte'
  import { clockText } from '../../shared/duration'
  import { desktopAudio, type Document, type Listing, type Request, type Row } from './client'

  let { request, words, locale, web = false }: {
    request: Request; words: Words; locale: Locale; web?: boolean
  } = $props()
  let list = $state<Listing>()
  let current = $state<Document>()
  let edit = $state<Document>()
  let query = $state('')
  let find = $state('')
  let date = $state('')
  let queue = $state(false)
  let calendar = $state(false)
  let month = $state(new Date())
  let period = $state('')
  let events = $state<Meeting[]>([])
  let selectedEvent = $state<Meeting>()
  let prompt = $state('')
  let kind = $state('transcript')
  let sent = $state(false)
  let range = ''
  let tab = $state<'transcript' | 'archiveSummary'>('transcript')
  let error = $state('')
  let busy = $state(false)
  let copied = $state(false)
  let audio = $state('')
  let player = $state<HTMLAudioElement>()
  let selected = $state(-1)
  const active = $derived(list?.meetings.filter(row => row.state !== 'ready').length ?? 0)
  const rows = $derived(list?.meetings.filter(row => (!queue || row.state !== 'ready')
    && (!date || new Date(row.started).toLocaleDateString('sv-SE') === date)
    && row.title.toLowerCase().includes(query.toLowerCase().trim())) ?? [])
  const schedule = $derived<Meeting[]>([...events, ...rows.map(row => ({
    id: 'archive-' + row.id, local_job_id: row.id, title: row.title, start: row.started,
    end: new Date(Date.parse(row.started) + Math.max(60, row.duration || 0) * 1000).toISOString(),
    account: 'studio', calendar: 'archive', calendar_name: words.archive, color: '#227451',
    description: '', attendees: [], all_day: false, start_date: null, end_date: null, url: '', meeting_url: '',
  }))])
  const printable = $derived(current?.segments.map(s => '[' + clockText(s.start) + '] ' + s.speaker + ': ' + s.text).join('\n\n') ?? '')
  const content = $derived(tab === 'transcript' ? printable : current?.summary ?? '')
  const tabs = ['transcript', 'archiveSummary'] as const
  let stopped = false
  let refreshing = false
  function format(started: string) {
    return new Date(started).toLocaleString(locale, { dateStyle: 'medium', timeStyle: 'short' })
  }
  function failure(reason: unknown) {
    error = String(reason).includes('409') || String(reason).includes('edited in the server') ? words.archiveConflict : words.archiveFailed
  }
  async function changeMonth(title: string, _day: Date, start: string, end: string) {
    period = title
    selectedEvent = undefined
    if (!list?.services?.calendar || range === start) return
    range = start
    try {
      const reply = await request<{ events: Meeting[] }>('events', { start, end })
      if (range === start) events = reply.events
    } catch (reason) { range = ''; failure(reason) }
  }
  function selectEvent(event: Meeting) {
    const row = rows.find(r => r.id === event.local_job_id)
    if (row && row.state === 'ready') void open(row)
    else selectedEvent = event
  }
  async function send(action: 'summarize' | 'drive') {
    if (!current || busy) return
    busy = true; error = ''; sent = false
    try {
      const row = await request<Document>(action, {
        id: current.id, revision: current.revision, kind, prompt,
        folder: list?.services?.folder,
      })
      if (action === 'drive') sent = true
      else { current = row; copied = false; tab = 'archiveSummary'; await refresh() }
    } catch (reason) { failure(reason) }
    finally { busy = false }
  }
  export async function refresh() {
    if (refreshing) return
    refreshing = true
    try {
      list = await request<Listing>('list', {})
      if (!current) error = ''
    } catch (reason) { failure(reason) }
    finally { refreshing = false }
  }
  function back() {
    if (audio.startsWith('blob:')) URL.revokeObjectURL(audio)
    audio = ''; current = undefined; edit = undefined; error = ''; find = ''; copied = false
    tab = 'transcript'; selected = -1; sent = false; kind = 'transcript'
  }
  onMount(() => {
    void refresh()
    const poll = setInterval(() => {
      if (!current && !document.hidden) void refresh()
    }, 5000)
    return () => { stopped = true; clearInterval(poll); back() }
  })
  async function open(row: Row) {
    if (busy) return
    busy = true
    error = ''
    try {
      if (row.state === 'failed') {
        await request('retry', { id: row.id, revision: row.revision })
        await refresh()
      } else if (row.state === 'ready') {
        current = await request<Document>('get', { id: row.id })
        prompt = words.archivePrompt
        if (web) audio = '/media/' + row.id + '/audio'
      }
    } catch (reason) { failure(reason) }
    finally { busy = false }
  }
  async function play(start: number) {
    if (!current || busy) return
    busy = true
    try {
      if (!audio) {
        const id = current.id
        const url = await desktopAudio(request, id)
        if (stopped || current?.id !== id) { URL.revokeObjectURL(url); return }
        audio = url
        await tick()
      }
      if (player) { player.currentTime = start; await player.play() }
    } catch (reason) { failure(reason) }
    finally { busy = false }
  }
  async function save() {
    if (!edit || busy) return
    busy = true
    try {
      current = await request<Document>('save', { ...edit })
      edit = undefined
      copied = false
      error = ''
      await refresh()
    } catch (reason) { failure(reason) }
    finally { busy = false }
  }
  function download() {
    const link = document.createElement('a')
    link.href = URL.createObjectURL(new Blob([content], { type: 'text/markdown' }))
    link.download = (current?.title ?? 'meeting') + '-' + tab + '.md'
    link.click()
    setTimeout(() => URL.revokeObjectURL(link.href), 1000)
  }
  function syncPosition() {
    const position = player?.currentTime ?? 0
    selected = current?.segments.findIndex(s => s.start <= position && s.end > position) ?? -1
  }
</script>

<div class="archive stack">
  {#if error}<p role="alert">{error}</p>{/if}
  {#if current}
    <div class="row spread wrap">
      <Button onclick={back} disabled={!!edit || busy}><ArrowLeft />{words.archiveBack}</Button>
      {#if edit}
        <div class="row">
          <Button onclick={() => { edit = undefined }} disabled={busy}>{words.cancel}</Button>
          <Button tone="primary" disabled={busy || !edit.title.trim()} onclick={save}><Check />{words.save}</Button>
        </div>
      {:else}
        <Button onclick={() => { edit = $state.snapshot(current); find = '' }}><Pencil />{words.archiveEdit}</Button>
      {/if}
    </div>
    {#if edit}
      <p class="muted">{words.archiveWarning}</p>
      <input aria-label={words.title} bind:value={edit.title} maxlength="500" />
    {:else}<h2>{current.title}</h2>{/if}
    <div class="muted row wrap">
      <span>{format(current.started)} · {clockText(current.duration)} · {current.model}</span>
      {#if web && current.original}
        <a href={'/media/' + current.id + '/original'} download={current.title + '.' + current.ext}>{words.archiveLocalCopy}</a>
      {/if}
    </div>
    {#if web && ['webm', 'mp4', 'mov', 'mkv'].includes(current.ext)}
      <details>
        <summary>{words.archiveVideo}</summary>
        <!-- svelte-ignore a11y_media_has_caption -->
        <video controls preload="none" src={'/media/' + current.id + '/original'}></video>
      </details>
    {/if}
    {#if audio}
      <AudioPlayer {words} src={audio} bind:player onTime={syncPosition} onError={() => { error = words.archiveFailed }} />
    {:else}
      <Button onclick={() => play(0)} disabled={busy}>{words.archiveAudio}</Button>
    {/if}
    <div class="row spread wrap">
      <div class="row">
        {#each tabs as name}
          <button type="button" class="tab" class:chosen={tab === name} onclick={() => { tab = name; copied = false }}>{words[name]}</button>
        {/each}
      </div>
      {#if !edit}
        <div class="row">
          <Button tone="icon" label={copied ? words.archiveCopied : words.copyTranscript}
            onclick={() => { void navigator.clipboard.writeText(content).then(() => { copied = true }).catch(failure) }}>
            {#if copied}<Check />{:else}<Copy />{/if}
          </Button>
          <Button tone="icon" label={words.download} onclick={download}><Download /></Button>
        </div>
      {/if}
    </div>
    {#if tab === 'archiveSummary'}
      {#if list?.services?.provider && !edit}
        <details>
          <summary>{words.sendSummary}</summary>
          <div class="stack">
            <textarea aria-label={words.summaryPrompt} bind:value={prompt}></textarea>
            <Button disabled={busy || !prompt.trim()} onclick={() => send('summarize')}>{words.archiveProvider} {list.services.provider}</Button>
          </div>
        </details>
      {/if}
      {#if edit}
        <textarea aria-label={words.archiveSummary} rows="14" bind:value={edit.summary}></textarea>
      {:else}
        {#if current.excerpt}<small class="muted">{words.archiveExtract}</small>{/if}
        <Markdown text={current.summary} />
      {/if}
    {:else}
      {#if !edit}<input type="search" placeholder={words.archiveFind} aria-label={words.archiveFind} bind:value={find} />{/if}
      {#each (edit ?? current).segments as line, index}
        {#if !find || (line.speaker + ' ' + line.text).toLowerCase().includes(find.toLowerCase())}
          <div class="line" class:playing={selected === index}>
            <button class="text-link" onclick={() => play(line.start)}>{clockText(line.start)}</button>
            {#if edit}
              <div class="stack">
                <input aria-label={words.speaker} bind:value={edit.segments[index].speaker} maxlength="256" />
                <textarea aria-label={words.transcript} bind:value={edit.segments[index].text}></textarea>
              </div>
            {:else}
              <div><strong>{line.speaker}</strong><p>{line.text}</p></div>
            {/if}
          </div>
        {/if}
      {/each}
    {/if}
    {#if list?.services?.folder && !edit}
      <details>
        <summary>{words.archiveDrive}</summary>
        <div class="stack">
          <small>{words.drive} · {list.services.folder}</small>
          <select aria-label={words.drive} bind:value={kind} onchange={() => { sent = false }}>
            <option value="transcript">{words.transcript}</option>
            <option value="summary">{words.archiveSummary}</option>
            <option value="audio">{words.archiveSound}</option>
            {#if current.original}<option value="original">{words.archiveVideo}</option>{/if}
          </select>
          <Button disabled={busy} onclick={() => send('drive')}>{words.archiveDrive}</Button>
          {#if sent}<span role="status">{words.saved}</span>{/if}
        </div>
      </details>
    {/if}
  {:else}
    <div class="row spread wrap">
      <div class="row wrap">
        <button type="button" class="tab" class:chosen={!queue && !calendar} onclick={() => { calendar = false; queue = false }}>{words.archiveAll} · {list?.meetings.length ?? 0}</button>
        <button type="button" class="tab" class:chosen={queue} onclick={() => { calendar = false; queue = true }}>{words.archiveQueue} · {active}</button>
        <button type="button" class="tab" class:chosen={calendar} onclick={() => { date = ''; queue = false; calendar = true }}>{words.calendar}</button>
      </div>
      <Button tone="icon" label={words.archiveRefresh} onclick={refresh}><RefreshCw /></Button>
    </div>
    <div class="row wrap filters">
      <label class="row"><Search /><input type="search" placeholder={words.searchTitle} aria-label={words.searchTitle} bind:value={query} /></label>
      {#if !calendar}<input type="date" aria-label={words.archiveDate} bind:value={date} />{/if}
    </div>
    {#if list}
      {#if Object.values(list.issues ?? {}).includes('pending')}<p role="status">{words.archivePending}</p>{/if}
      {#if calendar}
        <div class="row wrap">
          <Button label={words.previous} onclick={() => { month = new Date(month.getFullYear(), month.getMonth() - 1, 1) }}>‹</Button>
          <Button onclick={() => { month = new Date() }}>{words.today}</Button>
          <Button label={words.next} onclick={() => { month = new Date(month.getFullYear(), month.getMonth() + 1, 1) }}>›</Button>
          <strong>{period}</strong>
        </div>
        {#if selectedEvent}
          <div class="stack"><strong>{selectedEvent.title}</strong><p>{selectedEvent.description}</p></div>
        {/if}
        <div class="schedule">
          <CalendarGrid {words} {locale} view="dayGridMonth" date={month} events={schedule} jobs={[]}
            changed={changeMonth} select={selectEvent} />
        </div>
      {:else}
      <div>
        {#each rows as row (row.id)}
          <button type="button" class="meeting" disabled={busy || row.state === 'queued' || row.state === 'running'} onclick={() => open(row)}>
            <span class="kind">{#if row.original && ['webm','mov','mp4','mkv'].includes(row.ext)}<Film />{:else}<FileAudio2 />{/if}</span>
            <span class="name"><strong>{row.title}</strong>
              <small class="muted">{format(row.started)}{row.duration ? ' · ' + clockText(row.duration) : ''}</small>
              {#if list.issues?.[row.id] === 'conflict'}<small>{words.archiveNamed}</small>{/if}
              {#if row.state === 'failed'}<small>{words.archiveNoSpeech}</small>{/if}
            </span>
            <span class="status" class:done={row.state === 'ready'}>
              {row.state === 'failed' ? words.retry : words[row.state]}{row.state === 'running' && row.progress ? ' ' + Math.floor(row.progress * 100) + '%' : ''}
            </span>
            <ChevronRight />
          </button>
        {:else}
          <div class="empty muted"><FolderOpen />{words.archiveEmpty}</div>
        {/each}
      </div>
      {/if}
      <small class="muted">{(list.free / 1024 ** 3).toFixed(1)} {words.archiveFree}</small>
    {/if}
  {/if}
</div>

<style>
  .archive { padding: clamp(15px, 3vw, 32px); gap: 18px; overflow-wrap: anywhere; }
  .tab { background: transparent; border: 0; border-bottom: 2px solid transparent; padding: 9px 3px; font-weight: 570; color: var(--muted); }
  .chosen { border-color: var(--accent); color: var(--accent); }
  .filters label { flex: 1; min-width: 165px; padding-left: 10px; background: var(--soft); border-radius: 7px; color: var(--muted); }
  .filters input[type=search] { width: 100%; background: transparent; border: none; }
  .meeting { display: grid; grid-template-columns: auto minmax(0,1fr) auto auto; align-items: center; gap: 14px; width: 100%; text-align: left; padding: 16px 6px; border: none; background: transparent; border-bottom: 1px solid var(--line); }
  .meeting:hover, .playing { background: var(--soft); }
  .meeting:disabled { opacity: .8; }
  .kind { background: var(--accent-soft); color: var(--accent); display: grid; place-items: center; height: 40px; width: 40px; border-radius: 10px; }
  .status { font-size: 12px; color: var(--accent); }
  .done { color: var(--positive); }
  .name { display: grid; gap: 5px; }
  .line { display: grid; grid-template-columns: 65px minmax(0, 1fr); gap: 12px; align-items: start; line-height: 1.65; }
  .line strong { font-size: 12px; color: var(--muted); }
  .empty { display: grid; place-items: center; gap: 15px; padding: 60px 0; }
  .empty :global(svg) { width: 38px; height: 38px; stroke-width: 1.3; }
  video { width: 100%; max-height: 52vh; background: var(--ground); }
  a { color: var(--accent); }
  summary { cursor: pointer; }
  .schedule { height: max(480px, 60vh); min-width: 0; overflow: auto; }
  details .stack { margin-top: 12px; }
  [role=alert] { color: var(--danger); }
  @media(max-width:600px) {
    .meeting { grid-template-columns: auto minmax(0,1fr); gap: 8px; }
    .meeting > :global(svg) { display:none; }
    .status { grid-column: 2; }
  }
</style>
