<script lang="ts">
  import { onMount, tick, untrack } from 'svelte'
  import { ArrowLeft, Check, Copy, Download, History, Pencil, Trash2 } from '@lucide/svelte'
  import type { Locale, Meeting, Person, Segment, SummarySettings, TagColor, WorkspaceApi } from '../shared/contracts'
  import type { Words } from '../shared/i18n'
  import AudioPlayer from './shared/ui/AudioPlayer.svelte'
  import Button from './shared/ui/Button.svelte'
  import Markdown from './shared/ui/Markdown.svelte'
  import Modal from './shared/ui/Modal.svelte'
  import RichMarkdownEditor from './shared/ui/RichMarkdownEditor.svelte'
  import RecordingTags from './entities/recording/RecordingTags.svelte'
  import TagPicker from './entities/recording/TagPicker.svelte'
  import SummaryDialog from './features/library/SummaryDialog.svelte'
  import TranscriptPane from './features/library/TranscriptPane.svelte'
  import type { SpeakerChoice } from './features/library/speakerChoices'
  import { desktopAudio, download, failure, installed, openLink,
    type Document, type DocumentAction, type Listing, type Request } from './features/archive/client'
  import { clockText } from './shared/duration'

  let { initial, intent, api, configure, list, events, tags, renameTag, colors, setTagColor, request, words, locale, web, summary = false, back, refresh, lock, queued }: {
    renameTag?: (old: string, next: string) => Promise<void>; colors?: Record<string, TagColor>
    setTagColor?: (tag: string, color: TagColor) => Promise<void>
    api: WorkspaceApi; configure: () => void
    initial: Document; intent?: DocumentAction; summary?: boolean; list: Listing; events: Meeting[]; tags: string[]; request: Request
    words: Words; locale: Locale; web: boolean; back: () => void; refresh: () => Promise<void>
    lock: (value: boolean) => void; queued: () => void
  } = $props()
  let current = $state(untrack(() => initial))
  let edit = $state<Document>()
  let titleInput = $state<HTMLInputElement>()
  let eventInput = $state<HTMLSelectElement>()
  let summaryDialog = $state(false)
  let tagDialog = $state(false)
  let people = $state<Person[]>([])
  let prompts = $state<SummarySettings>()
  let prompt = $state('')
  let template = $state('')
  let kind = $state('transcript')
  let selectedFolder = $state('')
  const mediaKind = $derived(kind === 'audio' || kind === 'original' ? 'video' : kind)
  const folders = $derived(list.profile?.destinations.filter(item => item.kind === mediaKind) ?? [])
  const meeting = $derived(events.find(item => item.id === current.event))
  const policy = $derived(meeting && list.profile?.calendar_drive?.[meeting.account + '/' + meeting.calendar])
  const destination = $derived(selectedFolder || policy?.destinations[mediaKind as 'video' | 'summary' | 'transcript'] ||
    folders[0]?.id || '')
  let sent = $state(false)
  let tab = $state<'transcript' | 'archiveSummary' | 'archiveNotes' | 'archiveResults'>(untrack(() => summary ? 'archiveSummary' : 'transcript'))
  let error = $state('')
  let busy = $state(false)
  let copied = $state(false)
  let audio = $state(untrack(() => web && initial.audio ? '/media/' + initial.id + '/audio' : ''))
  let player = $state<HTMLAudioElement>()
  let selected = $state(-1)
  let playing = $state(false)
  let until = Infinity
  let stopped = false
  let versions = $state<number[]>()
  let version = $state<number>()
  let removing = $state(false)
  let model = $state(untrack(() => initial.model))
  let speakers = $state(untrack(() => initial.speakers ?? 0))
  const segments = $derived<Segment[]>(current.segments.map(line => ({
    ...line, timecode: clockText(line.start),
    speaker: people.find(person => person.id === line.person_id)?.name ?? line.speaker,
  })))
  const voices = $derived([...new Set(segments.map(s => s.speaker_id || s.speaker))].map(id => ({ id, name: id })))
  const printable = $derived(segments.map(s => '[' + s.timecode + '] ' + s.speaker + ': ' + s.text).join('\n\n'))
  const content = $derived(tab === 'archiveNotes' ? current.notes ?? '' : tab === 'archiveSummary' ? current.summary : printable)
  const tabs = ['transcript', 'archiveSummary', 'archiveNotes', 'archiveResults'] as const
  $effect(() => lock(!!edit || busy))
  function choose(id: string) {
    template = id
    prompt = prompts?.prompts.find(item => item.id === id)?.body ?? words.archivePrompt
  }
  onMount(() => {
    if (intent === 'rename' || intent === 'event') {
      edit = $state.snapshot(current)
      void tick().then(() => intent === 'event' ? eventInput?.focus() : titleInput?.select())
    }
    if (intent === 'export') tab = 'archiveResults'
    if (intent === 'summary') summaryDialog = true
    if (intent === 'tags') tagDialog = true
    if (intent === 'trash') removing = true
    choose('')
    void request<Person[]>('people', {}).then(rows => { if (Array.isArray(rows)) people = rows })
      .catch(e => { error = failure(e, words) })
    void request<SummarySettings>('summarySettings', {}).then(data => {
      if (!data.prompts) return
      prompts = data
      if (prompt === words.archivePrompt) choose(data.default_prompt)
    }).catch(e => { error = failure(e, words) })
    return () => { stopped = true; lock(false); if (audio.startsWith('blob:')) URL.revokeObjectURL(audio) }
  })

  async function run(task: () => Promise<void>, propagate = false) {
    if (busy) return
    busy = true
    error = ''
    try { await task() }
    catch (reason) {
      error = failure(reason, words)
      if (propagate) throw new Error(error)
    } finally { busy = false }
  }
  async function update(action: string, fields: Record<string, unknown> = {}) {
    current = await request<Document>(action, { id: current.id, revision: current.revision, ...fields })
    edit = undefined
    copied = false
    sent = false
    versions = undefined
    await refresh()
  }
  function save(fields: Partial<Document>, propagate = false) {
    return run(() => update('save', { ...current, ...fields }), propagate)
  }
  async function rename(old: string, next: string) {
    await run(async () => {
      await renameTag?.(old, next)
      current = await request<Document>('get', { id: current.id })
      versions = undefined
    }, true)
  }
  async function assign(indexes: number[], choice: SpeakerChoice) {
    await run(async () => {
      let person: Person | undefined
      if ('create_name' in choice) {
        person = await request<Person>('addPerson', { name: choice.create_name })
        people = [...people, person]
      } else if ('person_id' in choice) person = people.find(item => item.id === choice.person_id)
      const lines = $state.snapshot(current.segments)
      for (const index of indexes) {
        const line = lines[index]
        line.speaker_id = 'speaker_id' in choice ? choice.speaker_id : line.speaker_id ?? line.speaker
        line.person_id = person?.id
        line.speaker = person?.name ?? line.speaker_id
      }
      await update('save', { ...current, segments: lines })
    }, true)
  }
  async function copy(text: string) {
    try { await navigator.clipboard.writeText(text); copied = true; setTimeout(() => { copied = false }, 2000) }
    catch { error = words.archiveFailed }
  }
  async function play(start: number, end = Infinity) {
    if (playing && start === segments[selected]?.start) { player?.pause(); playing = false; return }
    await run(async () => {
      if (!audio) {
        const url = await desktopAudio(request, current.id)
        if (stopped) { URL.revokeObjectURL(url); return }
        audio = url
        await tick()
      }
      until = end
      if (player) { player.currentTime = start; await player.play() }
    })
  }
  function syncPosition() {
    if (!player) return
    const position = player.currentTime
    if (position >= until) { until = Infinity; player.pause() }
    selected = segments.findIndex(s => s.start <= position && s.end > position)
    playing = !player.paused
  }
</script>

<svelte:window onbeforeunload={e => { if (edit) { e.preventDefault(); e.returnValue = true } }} />
<div class="document stack">
  <div class="row spread wrap">
    <Button onclick={back} disabled={!!edit || busy}><ArrowLeft />{words.archiveBack}</Button>
    {#if edit}
      <div class="row">
        <Button onclick={() => { edit = undefined }} disabled={busy}>{words.cancel}</Button>
        <Button tone="primary" disabled={busy || !edit.title.trim()} onclick={() => save(edit!)}><Check />{words.save}</Button>
      </div>
    {:else}
      <div class="row wrap">
        <Button disabled={busy} onclick={() => { edit = $state.snapshot(current) }}><Pencil />{words.archiveEdit}</Button>
        <Button tone="icon" label={words.archiveVersions} disabled={busy} onclick={() => run(async () => {
          versions = await request<number[]>('versions', { id: current.id, revision: current.revision })
          version = versions[0]
        })}><History /></Button>
        <Button tone="icon" label={words.deleteRecording} disabled={busy} onclick={() => { removing = true }}><Trash2 /></Button>
      </div>
    {/if}
  </div>
  {#if error}<p role="alert">{error}</p>{/if}
  {#if edit}
    <p class="muted">{words.archiveWarning}</p>
    <label class="field">{words.title}<input bind:this={titleInput} bind:value={edit.title} maxlength="500" /></label>
    <label class="field">{words.attendees}<textarea bind:value={edit.attendees} maxlength="8000"></textarea></label>
    <label class="field">{words.pickEvent}
      <select bind:this={eventInput} bind:value={edit.event}>
        <option value="">{words.noLinkedEvent}</option>
        {#if edit.event && !events.some(e => e.id === edit?.event)}<option value={edit.event}>{words.eventLink}</option>{/if}
        {#each events as event}<option value={event.id}>{event.title} · {new Date(event.start).toLocaleDateString(locale)}</option>{/each}
      </select>
    </label>
    <label class="field">{words.archiveSummary}<textarea rows="6" bind:value={edit.summary} maxlength="1048576"></textarea></label>
    <h3>{words.archiveNotes}</h3>
    <RichMarkdownEditor text={edit.notes ?? ''} label={words.archiveNotes} {words}
      changed={value => { if (edit) edit.notes = value }} {openLink} />
  {:else}
    <h2>{current.title}</h2>
    <div class="muted row wrap small">
      <span>{new Date(current.started).toLocaleString(locale)} · {clockText(current.duration)} · {current.model}</span>
      <RecordingTags allTags={tags} tags={current.tags ?? []} {words} {colors}
        setColor={setTagColor} renameTag={renameTag ? rename : undefined} saveTags={value => save({ tags: value }, true)} />
    </div>
    {#if current.attendees}<p class="muted small">{words.attendees} · {current.attendees}</p>{/if}
    {#if !current.audio}
      <small class="muted">{words.textSyncMedia}</small>
    {:else if audio}
      <AudioPlayer {words} src={audio} bind:player onTime={syncPosition} onSeek={() => { until = Infinity }}
        onError={() => { error = words.archiveFailed }} />
    {:else}
      <Button onclick={() => play(0)} disabled={busy}>{words.archiveAudio}</Button>
    {/if}
    <div class="row wrap tabs">
      {#each tabs as name}
        <button type="button" aria-pressed={tab === name} onclick={() => { tab = name; copied = false }}>{words[name]}</button>
      {/each}
    </div>
    {#if copied}<span class="small muted" role="status">{words.archiveCopied}</span>{/if}
    {#if tab === 'transcript'}
      <div>
        <TranscriptPane {words} {segments} {people} speakers={voices} canPlay={!!current.audio} editable={!busy}
          speakerName={s => s.speaker} activeIndex={selected} {playing} play={line => play(line.start, line.end)}
          saveText={(_, index, text) => save({ segments: current.segments.map((s,i) => i === index ? { ...s, text } : s) }, true)}
          assign={(_, i, choice) => assign([i], choice)}
          assignGroup={(rows, choice) => assign(rows.map(r => r.index), choice)}
          copy={timed => copy(timed ? printable : segments.map(s => s.text).join('\n'))}
          download={() => download(current.title + '-transcript', printable)} />
      </div>
    {:else if tab === 'archiveResults'}
      {#if web && current.audio}
        <div class="row wrap">
          <a href={'/media/' + current.id + '/audio'} download={current.title + '.flac'}>{words.archiveSound} · FLAC</a>
          {#if current.original}
            <a href={'/media/' + current.id + '/original'} download={current.title + '.' + current.ext}>{words.archiveLocalCopy} · {current.ext}</a>
          {/if}
        </div>
        {#if ['webm', 'mp4', 'mov', 'mkv'].includes(current.ext)}
          <!-- svelte-ignore a11y_media_has_caption -->
          <video controls preload="none" src={'/media/' + current.id + '/original'}></video>
        {/if}
      {/if}
      <div class="row wrap">
        {#each [[words.transcript, printable], [words.archiveSummary, current.summary], [words.archiveNotes, current.notes ?? '']] as file}
          <Button disabled={!file[1]} onclick={() => download(current.title + '-' + file[0], file[1])}><Download />{file[0]}</Button>
        {/each}
      </div>
      {#if current.audio}
      <hr class="separator" />
      <h3>{words.archiveReprocess}</h3>
      <label class="field">{words.model}
        <select bind:value={model}>{#each installed(list) as id}<option>{id}</option>{/each}</select>
      </label>
      <label class="row"><input type="checkbox" checked={!!speakers} onchange={e => { speakers = e.currentTarget.checked ? -1 : 0 }} />{words.archiveShare}</label>
      {#if speakers}
        <label class="field">{words.speakerCount} · {words.archiveSplitHint}
          <input type="number" min="0" max="30" value={Math.max(0, speakers)} onchange={e => { speakers = +e.currentTarget.value || -1 }} />
        </label>
      {/if}
      <Button disabled={busy || !installed(list).includes(model)} onclick={() => run(async () => {
        await request('reprocess', { id: current.id, revision: current.revision, model, speakers })
        await refresh()
        queued()
      })}>{words.archiveReprocess}</Button>
      {/if}
    {:else}
      <div class="row wrap">
        <Button tone="icon" label={words.copyTranscript} onclick={() => copy(content)}><Copy /></Button>
        <Button onclick={() => download(current.title + '-' + tab, content)}><Download />{words.download}</Button>
        {#if tab === 'archiveSummary' && current.excerpt}<small class="muted">{words.archiveExtract}</small>{/if}
      </div>
      <Markdown text={content} {openLink} />
      {#if tab === 'archiveSummary'}
        <div><Button disabled={busy} onclick={() => { summaryDialog = true }}>{words.sendSummary}</Button></div>
        <details>
          <summary>{words.archiveProviderCopy}</summary>
          <div class="stack">
            <select aria-label={words.prompts} value={template} onchange={e => choose(e.currentTarget.value)}>
              <option value="">{words.builtinPrompt}</option>
              {#each prompts?.prompts ?? [] as item}<option value={item.id}>{item.name}</option>{/each}
            </select>
            <textarea aria-label={words.summaryPrompt} bind:value={prompt} rows="4" maxlength="24000"></textarea>
            <Button onclick={() => copy(prompt + '\n\n' + printable)}>{words.archiveProviderCopy}</Button>
            {#if !list.services?.provider}<p class="small muted">{words.archiveAiHint}</p>{/if}
          </div>
        </details>
      {/if}
    {/if}
    {#if list.services?.folder || list.profile?.destinations.length}
      <details>
        <summary>{words.archiveDrive}</summary>
        <div class="stack">
          {#if list.services?.folder}<small>{words.drive} · {list.services.folder}</small>{/if}
          <select aria-label={words.drive} bind:value={kind} onchange={() => { sent = false; selectedFolder = '' }}>
            <option value="transcript">{words.transcript}</option>
            <option value="summary">{words.archiveSummary}</option>
            {#if current.audio}<option value="audio">{words.archiveSound}</option>{/if}
            {#if current.original}<option value="original">{words.archiveVideo}</option>{/if}
          </select>
          {#if list.profile?.destinations.length}
            <select aria-label={words.chooseFolder} value={destination} onchange={event => { selectedFolder = event.currentTarget.value; sent = false }}>
              {#if list.services?.folder}<option value="admin">{list.services.folder}</option>{/if}
              {#each folders as folder}
                <option value={folder.id}>{folder.label} · {list.profile.accounts.find(item => item.id === folder.account)?.email}</option>
              {:else}
                {#if !list.services?.folder}
                <option value="">{words.webDestinationHint}</option>{/if}
              {/each}
            </select>
          {/if}
          <Button disabled={busy || !destination && !list.services?.folder} onclick={() => run(async () => {
            await request('drive', { id: current.id, revision: current.revision, kind,
              ...(destination && destination !== 'admin' ? { destination } : { folder: list.services?.folder }) })
            sent = true
          })}>{words.archiveDrive}</Button>
          {#if sent}<span role="status">{words.saved}</span>{/if}
        </div>
      </details>
    {/if}
  {/if}
</div>

{#if summaryDialog}
  <SummaryDialog {api} {words} {configure} job={current} initialPrompt={prompt || words.archivePrompt}
    close={() => { summaryDialog = false }} started={() => { summaryDialog = false }}
    submit={(agent_id, prompt, comment) => run(() => update('summarize', { agent_id, prompt, comment }), true)} />
{/if}
{#if tagDialog}
  <Modal title={words.editRecordingTags} label={words.close} close={() => { if (!busy) tagDialog = false }}>
    <TagPicker options={tags} value={current.tags ?? []} {words} {colors} rename={renameTag ? rename : undefined} label={words.editRecordingTags}
      save={value => save({ tags: value }, true)} dismiss={() => { tagDialog = false }} />
  </Modal>
{/if}
{#if removing || versions}
  <Modal title={removing ? words.deleteRecording : words.archiveVersions} label={words.close}
    close={() => { if (!busy) { removing = false; versions = undefined } }}>
    <div class="stack">
      <strong>{current.title}</strong>
      {#if removing}
        <p>{words.archiveTrashHint}</p>
        <Button disabled={busy} onclick={() => run(async () => {
          await request('trash', { id: current.id, revision: current.revision })
          await refresh()
          back()
        })}>{words.deleteRecording}</Button>
      {:else if versions?.length}
        <select aria-label={words.archiveVersions} bind:value={version}>
          {#each versions as item}<option value={item}>{words.promptRevision} {item}</option>{/each}
        </select>
        <Button disabled={busy} onclick={() => run(() => update('revert', { version }))}>{words.archiveRestore}</Button>
      {:else}<span>{words.promptRevision} {current.revision}</span>{/if}
      {#if error}<p role="alert">{error}</p>{/if}
    </div>
  </Modal>
{/if}

<style>
  .document { container-type: inline-size; padding: clamp(12px,2vw,24px); overflow-wrap: anywhere; }
  .tabs { gap: 12px; border-bottom: 1px solid var(--line); }
  .tabs button { background: transparent; border: 0; border-bottom: 2px solid transparent; padding: 9px 2px; color: var(--muted); }
  .tabs button[aria-pressed=true] { border-color: var(--accent); color: var(--accent); font-weight: 600; }
  video { width: 100%; max-height: 52vh; background: var(--ground); }
  a { color: var(--accent); }
  summary { cursor: pointer; color: var(--accent); }
  details .stack { margin-top: 12px; }
  [role=alert] { color: var(--danger); }
</style>
