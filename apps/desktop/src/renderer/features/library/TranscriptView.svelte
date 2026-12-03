<script lang="ts">
  import { Captions, Check, ExternalLink, FolderPlus, Play } from '@lucide/svelte'
  import type { Desktop, Destination, Locale, MediaKind, Meeting, Snapshot, Transcript } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import { dateLabel, time } from '../../shared/dates'
  import Button from '../../shared/ui/Button.svelte'
  import Modal from '../../shared/ui/Modal.svelte'
  import AudioPlayer from '../../shared/ui/AudioPlayer.svelte'
  import RecordingActions from '../../entities/recording/RecordingActions.svelte'
  import type { ExtraAction } from '../../entities/recording/extraAction'
  import RecordingMeta from '../../entities/recording/RecordingMeta.svelte'
  import SummaryCard from '../../entities/summary/SummaryCard.svelte'
  let { content, snapshot, words, locale, api, notice, updated, settings, review, retry, showMeeting, summarize, removeTranscript, rename, extra = [], exportRequest }: {
    content: Transcript; snapshot: Snapshot; words: Words; locale: Locale; api: Desktop
    notice: (text: string, error?: boolean) => void; updated: () => Promise<void>
    settings: () => void; review: boolean; retry: () => void
    showMeeting: (event: Meeting) => void; summarize: () => void; removeTranscript: () => void
    rename?: () => void; extra?: ExtraAction[]; exportRequest?: { id: string; nonce: number }
  } = $props()
  let editing = $state(false)
  let saving = $state(false)
  let expectedSpeakers = $state<number>()
  let names = $state<Record<string, string>>({})
  let overrides = $state<Record<string, string>>({})
  let sample = $state<HTMLAudioElement>()
  let audio = $state<HTMLAudioElement>()
  let cut = $state<number>()
  let sampleFrom = $state(0)
  let sampleTo = $state(0)
  let exportOpen = $state(false)
  let destinations = $state<Record<MediaKind, string>>({ video: '', transcript: '', summary: '' })
  let confirmed = $state<Record<MediaKind, boolean>>({ video: false, transcript: false, summary: false })
  const kinds: MediaKind[] = ['video', 'transcript', 'summary']
  let remove = $state(false)
  let selected = $state<number>()
  const job = $derived(content.job)
  let initialized = ''

  $effect(() => {
    if (initialized === job.id) return
    initialized = job.id
    names = { ...job.names }
    overrides = { ...job.overrides }
    expectedSpeakers = job.speaker_count ?? undefined
    editing = review
  })
  $effect(() => {
    if (review) {
      expectedSpeakers = job.speaker_count ?? undefined
      editing = true
    }
  })
  let handledExport = 0
  $effect(() => {
    if (!exportRequest || exportRequest.id !== job.id || exportRequest.nonce === handledExport) return
    handledExport = exportRequest.nonce
    exportOpen = true
  })

  const groups = $derived.by(() => {
    const map = new Map<string, typeof content.segments>()
    for (const line of content.segments) {
      const id = line.speaker_id ?? line.speaker
      if (!map.has(id)) map.set(id, [])
      map.get(id)!.push(line)
    }
    return [...map].map(([speaker, lines]) => ({
      speaker, example: [...lines].sort((a, b) => b.end - b.start - (a.end - a.start))[0],
      count: lines.length,
    }))
  })
  const progress = $derived(Object.values(snapshot.export_progress).filter((item) => item.id === job.id))
  const event = $derived(snapshot.events.find((item) => item.id === job.event_key))
  const personNames = $derived([...new Set([
    ...(snapshot.people ?? []).map((person) => person.name), ...job.attendees,
  ])].sort())
  const separating = $derived(job.diarization_state === 'queued' || job.diarization_state === 'running')
  const summaryRunning = $derived(snapshot.summaries?.[job.id]?.status === 'running')
  const savedFolders = $derived([...snapshot.destinations].sort((a, b) =>
    Number(Boolean(event && b.account === event.account)) - Number(Boolean(event && a.account === event.account))))
  const turns = $derived.by(() => {
    const result: { name: string; start: number; lines: Transcript['segments'] }[] = []
    content.segments.forEach((line, index) => {
      const name = speaker(line.speaker_id ?? line.speaker, index)
      const last = result.at(-1)
      if (last?.name === name) last.lines.push(line)
      else result.push({ name, start: index, lines: [line] })
    })
    return result
  })

  function selectDestination(kind: MediaKind, id: string) {
    destinations[kind] = id
    confirmed[kind] = false
    if (kind === 'video') remove = false
  }

  function destinationAccount(item: Destination) {
    return snapshot.accounts.find((entry) => entry.id === item.account)?.email
      ?? (item.type === 'drive' ? words.drive : words.local)
  }

  function needsConfirmation(item?: Destination) {
    return item?.type === 'drive' && !!job.event_key && event?.account !== item.account
  }

  function speaker(label: string, index?: number) {
    if (index !== undefined && overrides[index]) return overrides[index]
    if (names[label]) return names[label]
    if (label === 'UNKNOWN') return words.unknown
    const match = /^SPEAKER_(\d+)$/.exec(label)
    return match ? words.speaker + ' ' + (Number(match[1]) + 1) : label
  }

  async function action(fn: () => Promise<unknown>) {
    try { await fn() }
    catch (error) { notice(String((error as Error).message ?? error), true) }
  }

  function play(player: HTMLAudioElement | undefined, start: number, end?: number) {
    if (!player) return
    cut = end
    player.currentTime = start
    void player.play().catch((error) => notice(error.message, true))
  }

  function preview(start: number, end: number) {
    sampleFrom = start
    sampleTo = Math.min(end, start + 15)
    play(sample, sampleFrom, sampleTo)
  }

  function closeNames() {
    editing = false
    selected = undefined
    names = { ...job.names }
    overrides = { ...job.overrides }
    sample?.pause()
  }

  async function save(rerun = false) {
    if (saving) return
    saving = true
    const id = job.id
    const speakerCount = expectedSpeakers ?? null
    const submittedNames = { ...names }
    const submittedOverrides = { ...overrides }
    try {
      await action(async () => {
        if (!rerun || JSON.stringify(submittedNames) !== JSON.stringify(job.names)
          || JSON.stringify(submittedOverrides) !== JSON.stringify(job.overrides)) {
          await api.call('names', { id, names: submittedNames, overrides: submittedOverrides })
        }
        if (rerun) await api.call('rediarize', { id, speaker_count: speakerCount })
        if (job.id !== id) return
        editing = false
        selected = undefined
        sample?.pause()
        await updated()
        notice(rerun ? words.speakerSeparationQueued : words.speakerNamesSaved)
      })
    } finally {
      saving = false
    }
  }

  function addLocal(kind: MediaKind, save = false) {
    void action(async () => {
      const path = await api.choose('directory')
      if (!path) return
      const destination = await api.call<Destination>('localFolder', { path, kind })
      if (save) {
        exportTo(kind, destination)
        return
      }
      await updated()
      selectDestination(kind, destination.id)
    })
  }

  function exportTo(kind: MediaKind, destination: Destination) {
    void action(async () => {
      await api.call('export', {
        id: job.id, destination: destination.id, remove_video: kind === 'video' && remove,
        allow_cross_account: Boolean(needsConfirmation(destination) && confirmed[kind]),
      })
      notice(words.uploadStarted)
    })
  }
</script>

<article class="transcript">
  <div class="stack summary">
    <div class="heading">
      <div class="stack">
        <span class="small muted">{dateLabel(job.started, locale, { day: 'numeric', month: 'long', year: 'numeric' })} · {time(job.started, locale)}</span>
        <h2>{job.title}</h2>
      </div>
      <RecordingActions {job} {api} {words} act={action} {showMeeting} linked={event}
        summarize={summarize} remove={removeTranscript} transcribe={retry} {rename} {extra} {summaryRunning} />
    </div>
    {#if job.description}<p class="description">{job.description}</p>{/if}
    <RecordingMeta {job} {snapshot} {locale} {words} {showMeeting} audioDuration={content.duration}
      openLink={(url) => void action(() => api.openLink(url))}
      reveal={(kind) => void action(() => api.reveal(job.id, kind))}
      saveTags={async (tags) => { await api.call('setRecordingTags', { id: job.id, tags }); await updated() }}
      renameTag={async (oldTag, newTag) => { await api.call('renameRecordingTag', { old: oldTag, new: newTag }); await updated() }} />
    <SummaryCard summary={snapshot.summaries?.[job.id]} {words} open={() => void action(() => api.call('openSummary', { id: job.id }))}
      load={(id) => api.call('summaryMarkdown', { id })} openLink={(url) => void action(() => api.openLink(url))} />
  </div>
  {#if content.audio}
    <AudioPlayer bind:player={audio} {words} src={`studio-media://${job.id}/audio`}
      onError={() => notice(words.playerError, true)}
      onTime={() => { if (cut != null && audio && audio.currentTime >= cut) { audio.pause(); cut = undefined } }} />
  {/if}
  {#if content.segments.length}
    <details class="segments" open>
      <summary>{words.speakerTranscript}</summary>
      {#each turns as turn (turn.start)}
        <details class="speaker-turn" open>
          <summary>{turn.name} <small class="muted mono">{turn.lines[0].timecode.split('–')[0]}</small></summary>
          {#each turn.lines as line, offset}
            {@const index = turn.start + offset}
        <div class="segment">
          <button class="timecode mono" data-log="transcript.timecode" disabled={!content.audio} onclick={() => play(audio, line.start)}>
            {content.audio ? '' : '· '}{line.timecode.split('–')[0]}
          </button>
          <div>
            <button class="speaker-label" title={words.editSegment}
              onclick={() => { selected = index; overrides[index] = job.overrides[index] ?? '' }}>
              {speaker(line.speaker_id ?? line.speaker, index)}
            </button>
            <p>{line.text}</p>
          </div>
        </div>
          {/each}
        </details>
      {/each}
    </details>
  {:else}<div class="empty"><Captions /><p>{words.noSpeech}</p></div>{/if}
  {#if content.exports.length || progress.length}
    <div class="stack files">
      <h3>{words.archiveResults}</h3>
      {@render exportStatus()}
    </div>
  {/if}
</article>

{#snippet exportStatus()}
  {#each content.exports as item}
      <div class="row wrap"><span class="pill ok"><Check />{words.uploadDone}</span>
        <small>{item.kind === 'video' ? words.video : item.kind === 'summary' ? words.summaryTask : words.textFile}</small>
        {#if item.url}<Button onclick={() => void action(() => api.openLink(item.url!))}><ExternalLink />Drive</Button>
        {:else}<small class="muted overflow">{item.path}</small>{/if}
      </div>
  {/each}
  {#each progress as item}
    <progress value={item.progress} max="1" aria-label={words.exporting}></progress>
  {/each}
{/snippet}

{#if exportOpen}
  <Modal title={words.exportFiles} label={words.close} close={() => { exportOpen = false }}>
    <div class="stack">
      <div class="form-grid">
        {#each kinds as kind}
          {@const destination = savedFolders.find((item) => item.id === destinations[kind])}
          {#if (kind !== 'video' || content.source_available) && (kind !== 'summary' || snapshot.summaries?.[job.id]?.available)}
          <div class="stack" data-export-kind={kind}>
            <label class="field">{kind === 'video' ? words.video : kind === 'summary' ? words.summaryTask : words.textFile}
              <select value={destinations[kind]} onchange={(change) => selectDestination(kind, change.currentTarget.value)}>
                <option value="">{words.chooseFolder}</option>
                {#each savedFolders.filter((item) => item.kind === kind) as item}
                  <option value={item.id}>{item.label} · {destinationAccount(item)}</option>
                {/each}
              </select>
            </label>
            {#if destination && needsConfirmation(destination)}
              <label class="check"><input type="checkbox" bind:checked={confirmed[kind]} />
                {words.confirmDriveAccount} {destinationAccount(destination)}</label>
            {/if}
            {#if kind === 'video' && destination?.type === 'drive' && content.removable_video}
              <label class="check"><input type="checkbox" bind:checked={remove} />{words.removeVideo}</label>
            {/if}
            <div class="row wrap">
              <Button onclick={() => addLocal(kind, true)}><FolderPlus />{words.moveToFolder}</Button>
              {#if destination}
                <Button tone="primary" disabled={(needsConfirmation(destination) && !confirmed[kind])
                  || progress.some((item) => item.destination === destination.id)}
                  onclick={() => exportTo(kind, destination)}>{destination.type === 'local' ? words.move : words.upload}</Button>
              {/if}
            </div>
          </div>
          {/if}
        {/each}
      </div>
      {@render exportStatus()}
      <div class="modal-footer">
        <Button onclick={settings}>{words.useSettings}</Button>
        <Button onclick={() => { exportOpen = false }}>{words.later}</Button>
      </div>
    </div>
  </Modal>
{/if}

{#snippet personChoice(value: string | undefined, choose: (name: string) => void)}
  {#if personNames.length}
    <label class="field">{words.choosePerson}
      <select value={value ?? ''} onchange={(event) => choose(event.currentTarget.value)}>
        <option value="">—</option>
        {#each personNames as name}<option value={name}>{name}</option>{/each}
      </select>
    </label>
  {/if}
{/snippet}

{#if editing}
  <Modal title={words.who} label={words.close} close={closeNames}>
    <div class="stack">
      {#if content.audio || content.source_available}
        <form class="row wrap speaker-setup" onsubmit={(event) => { event.preventDefault(); void save(true) }}>
          <label class="field">{words.speakerCount}
            <input type="number" min="1" max="30" placeholder={words.automatic} bind:value={expectedSpeakers} />
          </label>
          <Button type="submit" disabled={saving || separating}>{words.rediarizeWithCount}</Button>
        </form>
      {/if}
      {#if content.audio}
        <AudioPlayer bind:player={sample} {words} src={`studio-media://${job.id}/audio`}
          onError={() => notice(words.playerError, true)}
          onTime={() => { if (sample && sampleTo && sample.currentTime >= sampleTo) sample.pause() }} />
      {/if}
      {#each groups as group (group.speaker)}
        {@const suggested = content.speaker_suggestions?.[group.speaker]}
        <div class="speaker-edit">
          <div class="row spread"><h3>{speaker(group.speaker)}</h3>
            {#if content.audio}
              <Button tone="icon" label={words.listen} onclick={() => preview(group.example.start, group.example.end)}><Play /></Button>
            {/if}
          </div>
          <p><small class="muted mono">{group.example.timecode}</small> · {group.example.text}</p>
          <label class="field">{words.otherName}
            <input maxlength="160" bind:value={names[group.speaker]} />
          </label>
          {@render personChoice(names[group.speaker], (name) => { names[group.speaker] = name })}
          {#if suggested && !names[group.speaker]}
            <Button onclick={() => { names[group.speaker] = suggested }}>{words.speakerSuggestion} · {suggested}</Button>
          {/if}
        </div>
      {/each}
      {#if !groups.length}<p class="muted">{words.unknown}</p>{/if}
      <div class="modal-footer"><Button onclick={closeNames}>{words.later}</Button>
        <Button tone="primary" disabled={saving || separating} onclick={() => void save()}><Check />{words.saveNames}</Button>
      </div>
    </div>
  </Modal>
{/if}

{#if selected !== undefined}
  {@const index = selected}
  <Modal title={words.editSegment} label={words.close} close={closeNames}>
    <div class="form"><p>{content.segments[selected].text}</p>
      <label class="field">{words.otherName}<input maxlength="160" bind:value={overrides[selected]} /></label>
      {@render personChoice(overrides[index], (name) => { overrides[index] = name })}
      <div class="modal-footer"><Button tone="primary" disabled={saving || separating} onclick={() => void save()}>{words.save}</Button></div>
    </div>
  </Modal>
{/if}

<style>
  .transcript { padding: 20px 23px; min-width: 0; }
  .summary h2 { font-size: 22px; overflow-wrap: anywhere; }
  .heading { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 8px; align-items: start; }
  .heading .stack { gap: 4px; }
  .description { white-space: pre-wrap; color: var(--muted); line-height: 1.5; }
  .speaker-setup { align-items: end; }
  .segments { border-top: 1px solid var(--line); margin-top: 13px; }
  .segments summary { cursor: pointer; font-weight: 620; padding: 9px 3px; }
  .speaker-turn { border-top: 1px solid var(--line); }
  .speaker-turn > summary { font-size: 12px; color: var(--muted); }
  .speaker-turn > summary small { margin-left: 5px; }
  .segment { display: grid; grid-template-columns: 70px 1fr; gap: 10px; padding: 12px 0; border-bottom: 1px solid var(--line); }
  .timecode, .speaker-label { padding: 0; text-align: left; border: 0; color: var(--accent); background: none; align-self: start; }
  .timecode { font-size: 11px; margin-top: 3px; }
  .speaker-label { font-weight: 640; font-size: 12px; }
  .timecode:hover:not(:disabled), .speaker-label:hover { text-decoration: underline; }
  .segment p { margin-top: 3px; line-height: 1.55; }
  .files { padding: 19px 0; }
  .speaker-edit { display: grid; gap: 7px; padding: 10px 0; border-bottom: 1px solid var(--line); }
  .speaker-edit p { line-height: 1.5; }
</style>
