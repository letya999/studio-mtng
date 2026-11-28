<script lang="ts">
  import { CalendarDays, Captions, Check, Copy, ExternalLink, FileText, FolderOpen, FolderPlus, Play, UserRound } from '@lucide/svelte'
  import type { Desktop, Destination, Locale, MediaKind, Meeting, Snapshot, Transcript } from '../../../shared/contracts'
  import type { Words } from '../../../shared/i18n'
  import { dateLabel, meetingTime, shortDate, time } from '../../shared/dates'
  import Button from '../../shared/ui/Button.svelte'
  import Modal from '../../shared/ui/Modal.svelte'
  import AudioPlayer from '../../shared/ui/AudioPlayer.svelte'
  let { content, snapshot, words, locale, api, notice, updated, settings, review, retry, showMeeting }: {
    content: Transcript; snapshot: Snapshot; words: Words; locale: Locale; api: Desktop
    notice: (text: string, error?: boolean) => void; updated: () => Promise<void>
    settings: () => void; review: boolean; retry: () => void
    showMeeting: (event: Meeting) => void
  } = $props()
  let editing = $state(false)
  let names = $state<Record<string, string>>({})
  let overrides = $state<Record<string, string>>({})
  let sample = $state<HTMLAudioElement>()
  let audio = $state<HTMLAudioElement>()
  let cut = $state<number>()
  let sampleFrom = $state(0)
  let sampleTo = $state(0)
  let exportOpen = $state(false)
  let destinations = $state<Record<MediaKind, string>>({ video: '', transcript: '' })
  let confirmed = $state<Record<MediaKind, boolean>>({ video: false, transcript: false })
  const kinds: MediaKind[] = ['video', 'transcript']
  let remove = $state(false)
  let selected = $state<number>()
  const job = $derived(content.job)
  let initialized = ''

  $effect(() => {
    if (initialized === job.id) return
    initialized = job.id
    names = { ...job.names }
    overrides = { ...job.overrides }
    editing = review
  })
  $effect(() => { if (review) editing = true })

  const groups = $derived.by(() => {
    const map = new Map<string, typeof content.segments>()
    for (const line of content.segments) {
      if (!map.has(line.speaker)) map.set(line.speaker, [])
      map.get(line.speaker)!.push(line)
    }
    return [...map].filter(([speaker]) => speaker !== 'UNKNOWN').map(([speaker, lines]) => ({
      speaker, example: [...lines].sort((a, b) => b.end - b.start - (a.end - a.start))[0],
      count: lines.length,
    }))
  })
  const progress = $derived(Object.values(snapshot.export_progress).filter((item) => item.id === job.id))
  const event = $derived(snapshot.events.find((item) => item.id === job.event_key))
  const eventKey = $derived(event ? event.account + '/' + event.calendar : '')
  const eventZone = $derived(snapshot.settings.calendar_zones?.[eventKey] ??
    snapshot.calendars.find((calendar) => calendar.account + '/' + calendar.id === eventKey)?.timeZone ??
    snapshot.settings.calendar_zone ?? 'local')
  const savedFolders = $derived([...snapshot.destinations].sort((a, b) =>
    Number(Boolean(event && b.account === event.account)) - Number(Boolean(event && a.account === event.account))))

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

  async function save() {
    await action(async () => {
      await api.call('names', { id: job.id, names, overrides })
      editing = false
      selected = undefined
      await updated()
    })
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
    <div class="row wrap">
      <span class="small muted">{dateLabel(job.started, locale, { day: 'numeric', month: 'long', year: 'numeric' })} · {time(job.started, locale)}</span>
    </div>
    <h2>{job.title}</h2>
    {#if job.description}<p class="description">{job.description}</p>{/if}
    {#if event}
      <div class="linked-event row wrap spread">
        <div class="stack">
          <small class="muted">{words.linkedMeeting} · {snapshot.settings.calendar_labels?.[eventKey] ?? event.calendar_name}</small>
          <strong>{event.title || words.noMeeting}</strong>
          <small class="muted">{event.start_date ?? shortDate(event.start, locale, eventZone)} ·
            {event.all_day ? words.allDay : meetingTime(event.start, event.end, eventZone)}</small>
          {#if snapshot.event_tags?.[event.id]?.length}
            <div class="row wrap">{#each snapshot.event_tags[event.id] as tag}<span class="pill">{tag}</span>{/each}</div>
          {/if}
        </div>
        <Button onclick={() => { if (event) showMeeting(event) }}><CalendarDays />{words.showLinkedMeeting}</Button>
      </div>
    {/if}
    <div class="row wrap">
      {#if content.segments.length}
        {#if job.state === 'ready'}
          <Button tone="primary" onclick={() => addLocal('transcript', true)}><FolderPlus />{words.saveMarkdown}</Button>
          <Button onclick={() => { exportOpen = true }}><FolderOpen />{words.exportFiles}</Button>
        {/if}
        <Button onclick={() => void action(async () => {
          await navigator.clipboard.writeText(content.segments.map((line, index) =>
            `[${line.timecode}] ${speaker(line.speaker, index)}: ${line.text}`).join('\n'))
          notice(words.copied)
        })}><Copy />{words.copyTranscript}</Button>
        <Button onclick={() => void action(() => api.reveal(job.id, 'result'))}><FileText />{words.revealText}</Button>
      {:else if content.source_available && job.origin !== 'history'}
        <Button tone="primary" onclick={retry}>{words.retry}</Button>
      {/if}
      {#if content.source_available}
        <Button onclick={() => void action(() => api.reveal(job.id, 'source'))}><FolderOpen />{words.revealVideo}</Button>
      {/if}
      {#if groups.length || job.state === 'review'}
        <Button tone={job.state === 'review' ? 'primary' : 'plain'} onclick={() => { editing = true }}>
          <UserRound />{words.who}
        </Button>
      {/if}
    </div>
  </div>
  {#if content.audio}
    <AudioPlayer bind:player={audio} {words} src={`studio-media://${job.id}/audio`}
      onError={() => notice(words.playerError, true)}
      onTime={() => { if (cut != null && audio && audio.currentTime >= cut) { audio.pause(); cut = undefined } }} />
  {/if}
  {#if content.segments.length}
    <div class="segments">
      {#each content.segments as line, index}
        <div class="segment">
          <button class="timecode mono" data-log="transcript.timecode" disabled={!content.audio} onclick={() => play(audio, line.start)}>
            {content.audio ? '' : '· '}{line.timecode.split('–')[0]}
          </button>
          <div>
            <button class="speaker-label" title={words.editSegment}
              onclick={() => { selected = index; overrides[index] = speaker(line.speaker, index) }}>
              {speaker(line.speaker, index)}
            </button>
            <p>{line.text}</p>
          </div>
        </div>
      {/each}
    </div>
  {:else}<div class="empty"><Captions /><p>{words.noSpeech}</p></div>{/if}
  <div class="stack files">
    <h3>{words.archiveResults}</h3>
    {@render exportStatus()}
  </div>
</article>

{#snippet exportStatus()}
  {#each content.exports as item}
      <div class="row wrap"><span class="pill ok"><Check />{words.uploadDone}</span>
        <small>{item.kind === 'video' ? words.video : words.textFile}</small>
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
          {#if kind !== 'video' || content.source_available}
          <div class="stack">
            <label class="field">{kind === 'video' ? words.video : words.textFile}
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
              <Button onclick={() => addLocal(kind)}><FolderPlus />{words.localFolder}</Button>
              {#if destination}
                <Button tone="primary" disabled={(needsConfirmation(destination) && !confirmed[kind])
                  || progress.some((item) => item.destination === destination.id)}
                  onclick={() => exportTo(kind, destination)}>{words.upload}</Button>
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

{#if editing}
  <Modal title={words.who} label={words.close} close={() => { editing = false; sample?.pause() }}>
    <div class="stack">
      {#if content.audio}
        <AudioPlayer bind:player={sample} {words} src={`studio-media://${job.id}/audio`}
          onError={() => notice(words.playerError, true)}
          onTime={() => { if (sample && sampleTo && sample.currentTime >= sampleTo) sample.pause() }} />
      {/if}
      <datalist id="speaker-names">{#each job.attendees as name}<option value={name}>{name}</option>{/each}</datalist>
      {#each groups as group (group.speaker)}
        <div class="speaker-edit">
          <div class="row spread"><h3>{speaker(group.speaker)}</h3>
            {#if content.audio}
              <Button tone="icon" label={words.listen} onclick={() => preview(group.example.start, group.example.end)}><Play /></Button>
            {/if}
          </div>
          <p><small class="muted mono">{group.example.timecode}</small> · {group.example.text}</p>
          <label class="field">{words.otherName}
            <input list="speaker-names" value={names[group.speaker] ?? ''} onchange={(event) => {
              names[group.speaker] = event.currentTarget.value
            }} />
          </label>
        </div>
      {/each}
      {#if !groups.length}<p class="muted">{words.unknown}</p>{/if}
      <div class="modal-footer"><Button onclick={() => { editing = false }}>{words.later}</Button>
        <Button tone="primary" onclick={() => void save()}><Check />{words.saveNames}</Button>
      </div>
    </div>
  </Modal>
{/if}

{#if selected !== undefined}
  <Modal title={words.editSegment} label={words.close} close={() => { selected = undefined }}>
    <div class="form"><p>{content.segments[selected].text}</p>
      <label class="field">{words.otherName}<input bind:value={overrides[selected]} /></label>
      <div class="modal-footer"><Button tone="primary" onclick={() => void save()}>{words.save}</Button></div>
    </div>
  </Modal>
{/if}

<style>
  .linked-event { padding: 9px 11px; border: 1px solid var(--line); border-radius: 7px; }
  .linked-event .stack { gap: 4px; min-width: 0; overflow-wrap: anywhere; }
  .transcript { padding: 20px 23px; min-width: 0; }
  .summary h2 { font-size: 22px; }
  .description { white-space: pre-wrap; color: var(--muted); line-height: 1.5; }
  .segments { border-top: 1px solid var(--line); margin-top: 13px; }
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
